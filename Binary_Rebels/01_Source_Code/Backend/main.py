import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if os.getenv("JANSETU_SKIP_DOTENV") != "1":
    load_dotenv(ROOT / ".env")

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.api.grievances import router
from backend.api.intake import router as intake_router
from backend.api.policy import router as policy_router
from backend.api.memory import router as memory_router
from backend.api.duplicates import router as duplicate_router
from backend.api.predictive import router as predictive_router
from backend.api.actions import router as action_router
from backend.api.auth import router as auth_router
from backend.api.citizens import router as citizen_router
from backend.core import citizen_auth
from backend.api.workflows import router as workflow_router
from backend.api.security_audit import router as security_router
from backend.api.evidence import router as evidence_router
from backend.api.followups import router as followup_router, citizen_router as notification_router

from backend.api.tasks import router as task_router
from backend.api.hotspots import router as hotspot_router
from backend.api.accountability import router as accountability_router
from backend.services import security_audit
from backend.core.database import initialize, transaction
from backend.core import security
from backend.workflows import orchestrator, monitor
from backend.observability import langfuse

LOG = logging.getLogger("jansetu.worker")

def create_app(database:Path|None=None,*,enforce_auth=True,monitor_enabled=None):
    db=Path(database) if database is not None else Path(os.environ.get("JANSETU_DB",ROOT/"data"/"jansetu.db"))
    enabled=enforce_auth if monitor_enabled is None else monitor_enabled

    @asynccontextmanager
    async def lifespan(app):
        initialize(db)
        # The ordinary local server prepares all policy model caches before serving
        # requests. Explicit test/embedded DBs opt in via the preparation CLI.
        if database is None:
            try:
                from backend.agents import predictive_agent
                result=await asyncio.to_thread(predictive_agent.prepare_all,db)
                for model in result["models"]:
                    if model["ready"]:
                        LOG.info("SLA model %s ready (%s)",model["policy_version"],model["action"])
                    else:
                        LOG.warning("SLA model %s unavailable: %s",model["policy_version"],model["message"])
            except Exception as exc:
                LOG.warning("SLA model preparation failed: %s; deadline monitoring remains available",type(exc).__name__)
        stop=asyncio.Event()
        async def worker():
            while not stop.is_set():
                try:await asyncio.to_thread(orchestrator.process_next,db)
                except Exception as exc:LOG.warning("Workflow worker check failed: %s",type(exc).__name__)
                try:await asyncio.wait_for(stop.wait(),timeout=2)
                except asyncio.TimeoutError:pass
        async def monitor_worker():
            while not stop.is_set():
                try:await asyncio.to_thread(monitor.cycle,db)
                except Exception as exc:LOG.warning("SLA monitor check failed: %s",type(exc).__name__)
                try:await asyncio.wait_for(stop.wait(),timeout=monitor.interval())
                except asyncio.TimeoutError:pass
        async def reply_worker():
            from backend.services import followups
            while not stop.is_set():
                try:await asyncio.to_thread(followups.cycle,db)
                except Exception as exc:LOG.warning("Citizen reply monitor failed: %s",type(exc).__name__)
                interval=min(5,followups.settings()["urgent_seconds"])
                try:await asyncio.wait_for(stop.wait(),timeout=interval)
                except asyncio.TimeoutError:pass
        async def delivery_worker():
            from backend.services import notifications
            while not stop.is_set():
                try:await asyncio.to_thread(notifications.dispatch,db)
                except Exception as exc:LOG.warning("Notification dispatch check failed: %s",type(exc).__name__)
                try:await asyncio.wait_for(stop.wait(),timeout=3)
                except asyncio.TimeoutError:pass
        async def exporter():
            while not stop.is_set():
                try:await asyncio.to_thread(langfuse.export_next,db)
                except Exception as exc:LOG.warning("Trace export check failed: %s",type(exc).__name__)
                try:await asyncio.wait_for(stop.wait(),timeout=5)
                except asyncio.TimeoutError:pass
        tasks=[asyncio.create_task(f()) for f in (worker,monitor_worker,reply_worker,exporter,delivery_worker)] if enabled else []
        try:yield
        finally:
            stop.set()
            if tasks:await asyncio.gather(*tasks,return_exceptions=True)

    app=FastAPI(title="JanSetu AI — Grievance Intelligence",version="1.0.0",
        description="Fictional local demonstration. Authenticated officer operations, citizen verification capabilities, six-agent workflows and safe simulated actions.",lifespan=lifespan)
    app.state.database=db
    app.state.enforce_auth=enforce_auth
    app.state.worker_enabled=enabled
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=["localhost","127.0.0.1","testserver"])

    @app.middleware("http")
    async def access(request:Request,call_next):
        path=request.url.path
        if path.startswith("/api/"):
            if enforce_auth:
                if request.method not in ("GET","HEAD","OPTIONS"):
                    origin=request.headers.get("origin")
                    if (origin and origin!=str(request.base_url).rstrip("/")) or request.headers.get("sec-fetch-site")=="cross-site":
                        return JSONResponse({"detail":"Cross-origin request not allowed."},status_code=403,headers={"Cache-Control":"no-store"})
                expected=request.headers.get("X-JanSetu-Citizen")
                if expected is not None:
                    account=await asyncio.to_thread(citizen_auth.active,request)
                    if not account or account["id"]!=expected:
                        return JSONResponse({"detail":"Citizen session changed or expired. Sign in to the original account again."},status_code=401,headers={"Cache-Control":"no-store"})
                if not security.public_route(request.method,path):
                    if not await asyncio.to_thread(security.active_session,request):
                        if request.method not in ("GET","HEAD","OPTIONS"):
                            await asyncio.to_thread(security_audit.add, db, "authorization_denied", ("officer_auth_required",))
                        return JSONResponse({"detail":"Officer sign-in required."},status_code=401,headers={"Cache-Control":"no-store"})
        response=await call_next(request)
        if path.startswith("/api/"):response.headers["Cache-Control"]="no-store"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["X-Frame-Options"]="DENY"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation(request,exc):
        # Avoid reflecting passwords, verification codes, recordings or complaints.
        return JSONResponse({"detail":"Invalid request. Check the required fields and formats."},status_code=422)

    for r in (router,intake_router,policy_router,memory_router,duplicate_router,predictive_router,action_router,auth_router,citizen_router,workflow_router,security_router,evidence_router,followup_router,notification_router,task_router,hotspot_router,accountability_router):
        app.include_router(r)

    @app.get("/",include_in_schema=False)
    def home():return FileResponse(ROOT/"frontend"/"index.html")

    @app.get("/sw.js",include_in_schema=False)
    def offline_shell():return FileResponse(ROOT / "frontend" / "sw.js",media_type="application/javascript",headers={"Cache-Control":"no-cache"})

    @app.get("/hotspots.js",include_in_schema=False)
    def hotspot_script():return FileResponse(ROOT/"frontend"/"hotspots.js",media_type="text/javascript")

    @app.get("/health",tags=["Health"])
    def health():
        with transaction(db) as conn:conn.execute("SELECT 1").fetchone()
        return {"status":"ok","database":"sqlite","mode":"local-sandbox"}
    return app

app=create_app()
