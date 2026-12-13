"""Dedicated hackathon judge demo authentication and sample-project routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import AuthenticatedCaller, get_current_user
from app.schemas.error import ErrorResponse
from app.schemas.persistence import JudgeDemoLoginResponse, JudgeSampleProjectResponse
from app.services.judge_demo_service import JudgeDemoService, get_judge_demo_service

router = APIRouter(tags=["Judge Demo"])


def _extract_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first_hop = forwarded.split(",", 1)[0].strip()
        if first_hop:
            return first_hop[:128]
    if request.client is not None and request.client.host:
        return request.client.host[:128]
    return "unknown"


@router.post(
    "/auth/judge-demo",
    response_model=JudgeDemoLoginResponse,
    summary="One-click authentication using the configured isolated judge demo account",
    responses={
        401: {"model": ErrorResponse, "description": "Judge demo credentials failed verification."},
        429: {"model": ErrorResponse, "description": "Too many judge demo login attempts."},
        503: {"model": ErrorResponse, "description": "Judge demo login is not configured."},
    },
)
async def judge_demo_login(
    request: Request,
    service: JudgeDemoService = Depends(get_judge_demo_service),
) -> JudgeDemoLoginResponse:
    """Issue a verified Supabase Auth session for the isolated hackathon judge account."""
    return await service.authenticate_judge_demo(client_ip=_extract_client_ip(request))


@router.post(
    "/projects/judge-sample",
    response_model=JudgeSampleProjectResponse,
    summary="Create or reuse the isolated ShopEase sample project and verified PDF document",
    responses={
        401: {"model": ErrorResponse, "description": "Authenticated session required."},
        429: {"model": ErrorResponse, "description": "Upload rate limit exceeded."},
        503: {"model": ErrorResponse, "description": "Database or storage unavailable."},
    },
)
async def load_judge_sample_project(
    caller: AuthenticatedCaller = Depends(get_current_user),
    service: JudgeDemoService = Depends(get_judge_demo_service),
) -> JudgeSampleProjectResponse:
    """Populate the ShopEase prompt and ShopEase_Project_Requirements.pdf idempotently."""
    return await service.load_shopease_sample_project(caller)
