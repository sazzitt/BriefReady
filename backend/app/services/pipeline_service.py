"""End-to-end BriefReady pipeline orchestration service."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
import inspect
import logging
import re
import time

from fastapi import Depends

from app.core.exceptions import AIProviderError
from app.schemas.analysis import AnalysisResponse
from app.schemas.generation import (
    BriefReadyPipelineResponse,
    ClarificationsRequest,
    DeliverablesRequest,
    ProjectBriefRequest,
)
from app.schemas.output_models import ClarificationQuestion, DeliverableItem, ProjectBrief
from app.schemas.requirement import ClientRequest, DocumentAnalysisContext, RequirementStatus
from app.services.analysis_service import AnalysisService, get_analysis_service
from app.services.brief_service import BriefService, get_brief_service
from app.services.clarification_service import ClarificationService, get_clarification_service
from app.services.deliverables_service import DeliverablesService, get_deliverables_service

logger = logging.getLogger(__name__)


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


class PipelineService:
    """Orchestrates analysis, clarifications, ProjectBrief, and deliverables generation."""

    def __init__(
        self,
        analysis_service: AnalysisService,
        clarification_service: ClarificationService,
        brief_service: BriefService,
        deliverables_service: DeliverablesService,
    ) -> None:
        self._analysis_service = analysis_service
        self._clarification_service = clarification_service
        self._brief_service = brief_service
        self._deliverables_service = deliverables_service
        self.last_used_model: str | None = None

    @staticmethod
    def _validate_cross_artifact_integrity(
        *,
        submitted_request: ClientRequest,
        analysis: AnalysisResponse,
        clarifications: list[ClarificationQuestion],
        brief: ProjectBrief,
        deliverables: list[DeliverableItem],
    ) -> None:
        """Enforce cross-artifact consistency across all generated BriefReady outputs."""
        if analysis.original_request != submitted_request.original_text:
            raise AIProviderError(
                message="Pipeline produced mismatched original_request text.",
            )

        req_by_id = {req.id: req for req in analysis.requirements}
        confirmed_ids = {
            req.id for req in analysis.requirements if req.status == RequirementStatus.CONFIRMED
        }
        clarifiable_ids = {
            req.id
            for req in analysis.requirements
            if req.status in {RequirementStatus.UNCLEAR, RequirementStatus.MISSING}
        }
        confirmed_titles = {_norm(req.title) for req in analysis.requirements if req.id in confirmed_ids}

        # 1. Verify clarification references and deterministic state
        for question in clarifications:
            if question.answered is not False or question.answer is not None:
                raise AIProviderError(
                    message="Pipeline returned non-deterministic clarification answer state.",
                )
            if not question.related_requirement_ids:
                raise AIProviderError(
                    message="Pipeline returned a clarification question without requirement references.",
                )
            for req_id in question.related_requirement_ids:
                if req_id not in req_by_id:
                    raise AIProviderError(
                        message="Pipeline returned a clarification referencing an unknown requirement ID.",
                    )
                if req_id not in clarifiable_ids:
                    raise AIProviderError(
                        message="Pipeline returned a clarification targeting a confirmed requirement.",
                    )

        # 2. Verify ProjectBrief does not promote unresolved items or contradict scope
        if not confirmed_ids and brief.scope_in:
            raise AIProviderError(
                message="Pipeline ProjectBrief included scope_in items without confirmed requirements.",
            )

        norm_scope_in = [_norm(s) for s in brief.scope_in]
        norm_scope_out = [_norm(s) for s in brief.scope_out]
        if any(item in set(norm_scope_out) for item in norm_scope_in):
            raise AIProviderError(
                message="Pipeline ProjectBrief contained contradictory scope_in and scope_out items.",
            )

        for req in analysis.requirements:
            if req.id in clarifiable_ids:
                norm_title = _norm(req.title)
                if len(norm_title) >= 4 and norm_title not in confirmed_titles:
                    pat = re.compile(rf"(?<!\w){re.escape(norm_title)}(?!\w)")
                    if any(pat.search(entry) for entry in norm_scope_in):
                        raise AIProviderError(
                            message="Pipeline ProjectBrief promoted an unresolved requirement into scope_in.",
                        )

        # 3. Verify deliverables references, completed flags, and scope_out exclusions
        for deliverable in deliverables:
            if deliverable.completed is not False:
                raise AIProviderError(
                    message="Pipeline returned a deliverable with completed=True.",
                )
            if not deliverable.related_requirement_ids:
                raise AIProviderError(
                    message="Pipeline returned a deliverable without requirement references.",
                )
            for req_id in deliverable.related_requirement_ids:
                if req_id not in req_by_id:
                    raise AIProviderError(
                        message="Pipeline returned a deliverable referencing an unknown requirement ID.",
                    )
                if req_id not in confirmed_ids:
                    raise AIProviderError(
                        message="Pipeline returned a deliverable backed by an unconfirmed requirement.",
                    )

        if PipelineService._deliverables_conflict_with_scope_out(
            deliverables, brief.scope_out
        ):
            raise AIProviderError(
                message="Pipeline returned a deliverable matching excluded scope_out.",
            )

    @staticmethod
    def _deliverables_conflict_with_scope_out(
        deliverables: Sequence[DeliverableItem],
        scope_out: Sequence[str],
    ) -> bool:
        """Return True if any deliverable title or description matches an excluded scope_out item."""
        norm_scope_out = [_norm(s) for s in scope_out]
        for deliverable in deliverables:
            del_title = _norm(deliverable.title)
            del_desc = _norm(deliverable.description)
            for excluded in norm_scope_out:
                if len(excluded) < 4:
                    continue
                excluded_pat = re.compile(rf"(?<!\w){re.escape(excluded)}(?!\w)")
                title_pat = (
                    re.compile(rf"(?<!\w){re.escape(del_title)}(?!\w)")
                    if len(del_title) >= 4
                    else None
                )
                if (
                    excluded_pat.search(del_title)
                    or excluded_pat.search(del_desc)
                    or (title_pat is not None and title_pat.search(excluded))
                ):
                    return True
        return False

    @staticmethod
    async def _emit_stage(
        stage_callback: Callable[[str], Awaitable[None] | None] | None,
        stage: str,
    ) -> None:
        if stage_callback is None:
            return
        res = stage_callback(stage)
        if inspect.isawaitable(res):
            await res

    def _resolve_active_model_name(self) -> str | None:
        for svc, attr in (
            (self._analysis_service, "_analyzer"),
            (self._brief_service, "_generator"),
            (self._deliverables_service, "_generator"),
        ):
            engine = getattr(svc, attr, None)
            model = getattr(engine, "model_name", None)
            if isinstance(model, str) and model.strip():
                return model.strip()
        return None

    def _should_parallelize_all_post_analysis(self) -> bool:
        """Run clarifications, brief, and deliverables in parallel when NVIDIA NIM is primary."""
        from app.services.ai_provider import FailoverAIAnalyzer
        from app.services.nvidia_analyzer import NvidiaNimAIAnalyzer

        engine = getattr(self._analysis_service, "_analyzer", None)
        if isinstance(engine, FailoverAIAnalyzer):
            engine = getattr(engine, "primary", None)
        return isinstance(engine, NvidiaNimAIAnalyzer)

    def _get_groq_tpm_pacing_seconds(self) -> float:
        """Return inter-stage pacing delay when running standalone Groq (8k TPM free tier)."""
        from app.services.groq_analyzer import GroqAIAnalyzer

        engine = getattr(self._analysis_service, "_analyzer", None)
        if type(engine) is GroqAIAnalyzer:
            backoff = getattr(engine, "_retry_backoff_seconds", 0.0)
            if isinstance(backoff, (int, float)) and backoff > 0.0:
                return min(1.5, float(backoff) * 2.0)
        return 0.0

    async def run_pipeline(
        self,
        request: ClientRequest,
        *,
        document_contexts: Sequence[DocumentAnalysisContext] | None = None,
        stage_callback: Callable[[str], Awaitable[None] | None] | None = None,
    ) -> BriefReadyPipelineResponse:
        """Execute the full BriefReady generation workflow with stage timing logs."""
        pipeline_t0 = time.perf_counter()

        # Step 1: Requirement extraction and classification
        await self._emit_stage(stage_callback, "analyzing_requirements")
        t_analyze = time.perf_counter()
        logger.info("Pipeline stage started: stage=analyze")
        try:
            if document_contexts:
                sig = inspect.signature(self._analysis_service.analyze_client_request)
                if "document_contexts" in sig.parameters:
                    analysis = await self._analysis_service.analyze_client_request(
                        request, document_contexts=document_contexts
                    )
                else:
                    analysis = await self._analysis_service.analyze_client_request(request)
            else:
                analysis = await self._analysis_service.analyze_client_request(request)
        except Exception as exc:
            logger.warning(
                "Pipeline stage failed: stage=analyze duration_ms=%.1f error_type=%s",
                (time.perf_counter() - t_analyze) * 1000,
                type(exc).__name__,
            )
            raise
        logger.info(
            "Pipeline stage completed: stage=analyze duration_ms=%.1f requirements=%d",
            (time.perf_counter() - t_analyze) * 1000,
            len(analysis.requirements),
        )

        # Step 2 + 3: Run clarifications in parallel with brief -> deliverables on high-TPM
        # engines (Gemini / failover), or pace sequentially on standalone Groq to stay under 8k TPM.
        await self._emit_stage(stage_callback, "identifying_artifacts")
        pacing_seconds = self._get_groq_tpm_pacing_seconds()

        async def _run_clarifications():
            t_clarif = time.perf_counter()
            logger.info("Pipeline stage started: stage=clarifications")
            try:
                resp = await self._clarification_service.generate_clarifications(
                    ClarificationsRequest(
                        analysis=analysis,
                        project_context=request.project_context,
                    )
                )
            except Exception as exc:
                logger.warning(
                    "Pipeline stage failed: stage=clarifications duration_ms=%.1f error_type=%s",
                    (time.perf_counter() - t_clarif) * 1000,
                    type(exc).__name__,
                )
                raise
            logger.info(
                "Pipeline stage completed: stage=clarifications duration_ms=%.1f count=%d",
                (time.perf_counter() - t_clarif) * 1000,
                len(resp.questions),
            )
            return resp

        async def _run_brief():
            t_brief = time.perf_counter()
            logger.info("Pipeline stage started: stage=brief")
            try:
                brief_res = await self._brief_service.generate_brief(
                    ProjectBriefRequest(
                        analysis=analysis,
                        project_context=request.project_context,
                    )
                )
            except Exception as exc:
                logger.warning(
                    "Pipeline stage failed: stage=brief duration_ms=%.1f error_type=%s",
                    (time.perf_counter() - t_brief) * 1000,
                    type(exc).__name__,
                )
                raise
            logger.info(
                "Pipeline stage completed: stage=brief duration_ms=%.1f",
                (time.perf_counter() - t_brief) * 1000,
            )
            return brief_res

        async def _run_deliverables(brief_res: ProjectBrief | None):
            await self._emit_stage(stage_callback, "generating_brief")
            t_del = time.perf_counter()
            logger.info("Pipeline stage started: stage=deliverables")
            try:
                del_res = await self._deliverables_service.generate_deliverables(
                    DeliverablesRequest(analysis=analysis, project_brief=brief_res)
                )
            except Exception as exc:
                logger.warning(
                    "Pipeline stage failed: stage=deliverables duration_ms=%.1f error_type=%s",
                    (time.perf_counter() - t_del) * 1000,
                    type(exc).__name__,
                )
                raise
            logger.info(
                "Pipeline stage completed: stage=deliverables duration_ms=%.1f count=%d",
                (time.perf_counter() - t_del) * 1000,
                len(del_res.deliverables),
            )
            return del_res

        if pacing_seconds > 0.0:
            await asyncio.sleep(pacing_seconds)
            brief = await _run_brief()
            await asyncio.sleep(pacing_seconds)
            deliverables_response = await _run_deliverables(brief)
            await asyncio.sleep(pacing_seconds)
            clarifications_response = await _run_clarifications()
        elif self._should_parallelize_all_post_analysis():
            clarifications_response, brief, deliverables_response = await asyncio.gather(
                _run_clarifications(),
                _run_brief(),
                _run_deliverables(None),
            )
            if brief.scope_out and self._deliverables_conflict_with_scope_out(
                deliverables_response.deliverables, brief.scope_out
            ):
                logger.info(
                    "Regenerating deliverables with brief context after parallel scope_out overlap"
                )
                deliverables_response = await _run_deliverables(brief)
        else:
            async def _run_brief_then_deliverables():
                brief_res = await _run_brief()
                del_res = await _run_deliverables(brief_res)
                return brief_res, del_res

            clarifications_response, (brief, deliverables_response) = await asyncio.gather(
                _run_clarifications(),
                _run_brief_then_deliverables(),
            )

        # Step 4: Cross-artifact referential integrity verification
        await self._emit_stage(stage_callback, "preparing_results")
        self._validate_cross_artifact_integrity(
            submitted_request=request,
            analysis=analysis,
            clarifications=clarifications_response.questions,
            brief=brief,
            deliverables=deliverables_response.deliverables,
        )
        logger.info(
            "Pipeline completed: total_duration_ms=%.1f",
            (time.perf_counter() - pipeline_t0) * 1000,
        )

        self.last_used_model = self._resolve_active_model_name()
        return BriefReadyPipelineResponse(
            analysis=analysis,
            clarifications=clarifications_response.questions,
            brief=brief,
            deliverables=deliverables_response.deliverables,
        )


def get_pipeline_service(
    analysis_service: AnalysisService = Depends(get_analysis_service),
    clarification_service: ClarificationService = Depends(get_clarification_service),
    brief_service: BriefService = Depends(get_brief_service),
    deliverables_service: DeliverablesService = Depends(get_deliverables_service),
) -> PipelineService:
    """FastAPI dependency provider composing all Phase 3 services."""
    return PipelineService(
        analysis_service=analysis_service,
        clarification_service=clarification_service,
        brief_service=brief_service,
        deliverables_service=deliverables_service,
    )
