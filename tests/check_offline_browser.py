"""Optional real Chromium check. Run with Playwright installed; no external API calls."""
import os
from pathlib import Path
import shutil
import socket
import tempfile
from threading import Thread
import time
from unittest.mock import patch

from playwright.sync_api import sync_playwright
import uvicorn
from backend.core.database import transaction
from backend.main import create_app


def counts(path):
    with transaction(path) as db:
        return tuple(db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                     for t in ("tickets","submission_receipts","policy_runs"))


def demo():
    with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ,{"GEMINI_API_KEY":"","JANSETU_LANGFUSE_EXPORT":"0","JANSETU_OFFICER_PASSWORD":"demo-browser-test-password"}):
        db=Path(temp)/"browser.db"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(create_app(db,monitor_enabled=False),host="127.0.0.1",port=port,log_level="warning"))
        thread=Thread(target=server.run,daemon=True);thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.05)
            assert server.started
            with sync_playwright() as engine:
                executable=os.getenv("JANSETU_CHROMIUM")
                if not executable and not Path(engine.chromium.executable_path).is_file():
                    executable=shutil.which("chromium") or shutil.which("google-chrome")
                browser=engine.chromium.launch(executable_path=executable,args=["--no-sandbox"])
                context=browser.new_context()
                page=context.new_page()
                errors=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{port}/")
                page.evaluate("navigator.serviceWorker.ready")
                page.wait_for_function("navigator.serviceWorker.controller !== null")
                page.get_by_role("button",name="Report a problem").click()
                page.locator("#message").fill("Fictional water pipe leaking in the public square.")
                page.locator("#sendChat").click()
                page.get_by_text("Draft saved on this browser.",exact=True).wait_for()
                assert counts(db)==(0,0,0)
                context.set_offline(True)
                page.reload(wait_until="domcontentloaded")
                page.get_by_role("button",name="Report a problem").click()
                page.wait_for_selector("#message")
                assert "Fictional water pipe leaking" in page.locator("#chatlog").inner_text()
                page.locator("#message").fill("Nanded")
                page.locator("#sendChat").click()
                page.locator("#confirmDraft").wait_for()
                page.locator("#confirmDraft").click()
                page.get_by_text("Pending submission",exact=True).wait_for()
                key=page.evaluate("JSON.parse(localStorage.getItem('jansetu-pending-v1')).key")
                assert counts(db)==(0,0,0)
                page.reload(wait_until="domcontentloaded")
                page.get_by_text("Pending submission",exact=True).wait_for()
                assert page.evaluate("JSON.parse(localStorage.getItem('jansetu-pending-v1')).key")==key
                context.set_offline(False)
                page.get_by_text("Track grievances",exact=True).last.wait_for(timeout=20000)
                page.wait_for_function("localStorage.getItem('jansetu-pending-v1')===null")
                assert counts(db)==(1,1,1),counts(db)
                first_id=page.evaluate("JSON.parse(localStorage.getItem('jansetu-case-ids'))[0]")
                assert first_id.startswith("JS-")
                # The server receives a successful second request, but its response is lost.
                page.get_by_role("button",name="Report a problem").click()
                page.locator("#message").fill("Fictional streetlight not working.")
                page.locator("#sendChat").click()
                page.locator("#message").fill("Another public ward")
                page.locator("#sendChat").click()
                page.locator("#confirmDraft").wait_for()
                seen=[]
                def lose_response(route):
                    seen.append(route.request.headers.get("idempotency-key"))
                    if len(seen)==1:
                        response=route.fetch()
                        assert response.status==201,response.status
                        route.abort()
                    else:
                        route.continue_()
                context.route("**/api/tickets",lose_response)
                page.locator("#confirmDraft").click()
                page.get_by_text("Pending submission",exact=True).wait_for()
                page.wait_for_function("document.getElementById('pendingStatus')?.textContent.includes('interrupted')")
                assert counts(db)==(2,2,2)
                page.locator("#retryPending").click()
                page.wait_for_function("localStorage.getItem('jansetu-pending-v1')===null",timeout=20000)
                assert counts(db)==(2,2,2),counts(db)
                assert len(seen)>=2 and len(set(seen))==1,seen
                assert first_id in page.evaluate("JSON.parse(localStorage.getItem('jansetu-case-ids'))")
                assert not errors,errors
                browser.close()
        finally:
            server.should_exit=True
            thread.join(timeout=10)
    print("Chromium: offline shell, saved draft, pending refresh, reconnect, lost-response replay and one receipt per intent passed.")


if __name__=="__main__":
    demo()
