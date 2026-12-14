from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from opspilot_common.config import get_settings

from .routers import (
    actions_router,
    auth_router,
    health_router,
    knowledge_router,
    metrics_router,
    tickets_router,
)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="OpsPilot API",
        version="0.1.0",
        description="Human-in-the-loop AI Support Triage & Transactional Execution Control Plane",
    )

    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins or ["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(tickets_router)
    app.include_router(actions_router)
    app.include_router(knowledge_router)
    app.include_router(metrics_router)

    return app


app = create_app()
