import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from backend.api.grievances import router
from backend.api.intake import router as intake_router
from backend.api.policy import router as policy_router
from backend.api.memory import router as memory_router
from backend.api.duplicates import router as duplicate_router
from backend.core.database import initialize, transaction

ROOT = Path(__file__).resolve().parents[1]

def create_app(database: Path | None = None):
    db = Path(database) if database is not None else Path(
        os.environ.get("JANSETU_DB", ROOT / "data" / "jansetu.db")
    )

    @asynccontextmanager
    async def lifespan(app):
        initialize(db)
        yield

    app = FastAPI(
        title="JanSetu AI — Local Development Sandbox",
        version="0.6.0",
        description="Phase 5 local-only prototype. Fictional data only. "
                    "Role simulation, not authenticated access.",
        lifespan=lifespan,
    )
    app.state.database = db
    app.include_router(router)
    app.include_router(intake_router)
    app.include_router(policy_router)
    app.include_router(memory_router)
    app.include_router(duplicate_router)

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(ROOT / "frontend" / "index.html")

    @app.get("/health", tags=["Health"])
    def health():
        with transaction(db) as conn:
            conn.execute("SELECT 1").fetchone()
        return {"status": "ok", "database": "sqlite", "mode": "local-sandbox"}

    return app

app = create_app()
