from .actions import router as actions_router
from .auth import router as auth_router
from .health import router as health_router
from .knowledge import router as knowledge_router
from .metrics import router as metrics_router
from .tickets import router as tickets_router

__all__ = [
    "actions_router",
    "auth_router",
    "health_router",
    "knowledge_router",
    "metrics_router",
    "tickets_router",
]
