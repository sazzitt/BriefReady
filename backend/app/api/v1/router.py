"""Version 1 API router aggregation."""

from fastapi import APIRouter

from app.api.routes.analysis import router as analysis_router
from app.api.routes.brief import router as brief_router
from app.api.routes.clarifications import router as clarifications_router
from app.api.routes.deliverables import router as deliverables_router
from app.api.routes.pipeline import router as pipeline_router
from app.api.routes.client_review import router as client_review_router
from app.api.routes.judge_demo import router as judge_demo_router
from app.api.routes.projects import router as projects_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(analysis_router)
api_v1_router.include_router(clarifications_router)
api_v1_router.include_router(brief_router)
api_v1_router.include_router(deliverables_router)
api_v1_router.include_router(pipeline_router)
api_v1_router.include_router(projects_router)
api_v1_router.include_router(client_review_router)
api_v1_router.include_router(judge_demo_router)
