"""Unit tests for BriefReady core Pydantic schemas and validation rules."""

import pytest
from pydantic import ValidationError

from app.schemas import (
    AnalysisResponse,
    ClarificationPriority,
    ClarificationQuestion,
    ClientRequest,
    DeliverableItem,
    ProjectBrief,
    Requirement,
    RequirementStatus,
)


def _make_requirement(
    req_id: str = "REQ-001",
    title: str = "User Authentication",
    description: str = "Users must be able to sign in with email and password.",
    status: RequirementStatus = RequirementStatus.CONFIRMED,
    source_text: str | None = "Users should log in using email and password.",
    clarification_needed: bool = False,
) -> Requirement:
    return Requirement(
        id=req_id,
        title=title,
        description=description,
        status=status,
        source_text=source_text,
        clarification_needed=clarification_needed,
    )


class TestRequirementStatus:
    """Tests for RequirementStatus enum."""

    def test_exact_status_values(self) -> None:
        assert [status.value for status in RequirementStatus] == [
            "CONFIRMED",
            "UNCLEAR",
            "MISSING",
        ]


class TestClientRequest:
    """Tests for ClientRequest schema."""

    def test_valid_client_request_minimal(self) -> None:
        req = ClientRequest(original_text="  Build a client portal with login and project tracking.  ")
        assert req.original_text == "Build a client portal with login and project tracking."
        assert req.project_context is None

    def test_valid_client_request_with_context(self) -> None:
        req = ClientRequest(
            original_text="Need an e-commerce checkout page.",
            project_context="  B2C retail web app  ",
        )
        assert req.project_context == "B2C retail web app"

    def test_blank_optional_context_normalizes_to_none(self) -> None:
        req = ClientRequest(
            original_text="Need a booking system.",
            project_context="   \t  ",
        )
        assert req.project_context is None

    @pytest.mark.parametrize("bad_text", ["", "   ", "\n\t  "])
    def test_empty_or_whitespace_original_text_rejected(self, bad_text: str) -> None:
        with pytest.raises(ValidationError):
            ClientRequest(original_text=bad_text)

    def test_missing_original_text_rejected(self) -> None:
        with pytest.raises(ValidationError):
            ClientRequest.model_validate({})


class TestRequirement:
    """Tests for Requirement schema."""

    @pytest.mark.parametrize(
        ("status", "source_text", "clarification_needed"),
        [
            (RequirementStatus.CONFIRMED, "Needs email login.", False),
            (RequirementStatus.UNCLEAR, "Make it fast and modern.", True),
            (RequirementStatus.MISSING, None, True),
        ],
    )
    def test_valid_requirement_all_statuses(
        self,
        status: RequirementStatus,
        source_text: str | None,
        clarification_needed: bool,
    ) -> None:
        item = _make_requirement(
            status=status,
            source_text=source_text,
            clarification_needed=clarification_needed,
        )
        assert item.status == status
        assert item.source_text == source_text
        assert item.clarification_needed is clarification_needed

    def test_blank_source_text_normalizes_to_none(self) -> None:
        item = _make_requirement(status=RequirementStatus.MISSING, source_text="   ", clarification_needed=True)
        assert item.source_text is None

    @pytest.mark.parametrize("invalid_status", ["APPROVED", "confirmed", "PENDING", "", 123])
    def test_invalid_status_rejected(self, invalid_status: object) -> None:
        with pytest.raises(ValidationError):
            Requirement.model_validate(
                {
                    "id": "REQ-001",
                    "title": "Auth",
                    "description": "Email login.",
                    "status": invalid_status,
                    "source_text": "Email login",
                    "clarification_needed": False,
                }
            )

    @pytest.mark.parametrize("missing_field", ["id", "title", "description", "status", "clarification_needed"])
    def test_missing_required_fields_rejected(self, missing_field: str) -> None:
        payload = {
            "id": "REQ-001",
            "title": "Auth",
            "description": "Email login.",
            "status": "CONFIRMED",
            "source_text": "Email login",
            "clarification_needed": False,
        }
        del payload[missing_field]
        with pytest.raises(ValidationError):
            Requirement.model_validate(payload)

    @pytest.mark.parametrize("field", ["id", "title", "description"])
    def test_empty_required_strings_rejected(self, field: str) -> None:
        payload = {
            "id": "REQ-001",
            "title": "Auth",
            "description": "Email login.",
            "status": "CONFIRMED",
            "source_text": "Email login",
            "clarification_needed": False,
        }
        payload[field] = "   "
        with pytest.raises(ValidationError):
            Requirement.model_validate(payload)


class TestAnalysisResponse:
    """Tests for AnalysisResponse schema and count consistency."""

    def test_valid_analysis_response_all_three_statuses(self) -> None:
        requirements = [
            _make_requirement(
                req_id="REQ-001",
                title="Admin Dashboard",
                status=RequirementStatus.CONFIRMED,
                source_text="We need an admin dashboard.",
                clarification_needed=False,
            ),
            _make_requirement(
                req_id="REQ-002",
                title="Fast Performance",
                status=RequirementStatus.UNCLEAR,
                source_text="It should load very fast.",
                clarification_needed=True,
            ),
            _make_requirement(
                req_id="REQ-003",
                title="Hosting Environment",
                status=RequirementStatus.MISSING,
                source_text=None,
                clarification_needed=True,
            ),
        ]

        response = AnalysisResponse(
            original_request="We need an admin dashboard. It should load very fast.",
            requirements=requirements,
            total_requirements=3,
            confirmed_count=1,
            unclear_count=1,
            missing_count=1,
        )
        assert response.total_requirements == 3
        assert response.confirmed_count == 1
        assert response.unclear_count == 1
        assert response.missing_count == 1

    def test_valid_empty_requirements_response(self) -> None:
        response = AnalysisResponse(
            original_request="Initial placeholder text.",
            requirements=[],
            total_requirements=0,
            confirmed_count=0,
            unclear_count=0,
            missing_count=0,
        )
        assert response.total_requirements == 0

    def test_empty_original_request_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AnalysisResponse(
                original_request="   ",
                requirements=[],
                total_requirements=0,
                confirmed_count=0,
                unclear_count=0,
                missing_count=0,
            )

    @pytest.mark.parametrize(
        "counts",
        [
            {"total_requirements": 2, "confirmed_count": 1, "unclear_count": 1, "missing_count": 1},
            {"total_requirements": 3, "confirmed_count": 2, "unclear_count": 1, "missing_count": 1},
            {"total_requirements": 3, "confirmed_count": 1, "unclear_count": 0, "missing_count": 1},
            {"total_requirements": 3, "confirmed_count": 1, "unclear_count": 1, "missing_count": 0},
        ],
    )
    def test_inconsistent_counts_rejected(self, counts: dict[str, int]) -> None:
        requirements = [
            _make_requirement(req_id="REQ-001", status=RequirementStatus.CONFIRMED),
            _make_requirement(req_id="REQ-002", status=RequirementStatus.UNCLEAR, clarification_needed=True),
            _make_requirement(
                req_id="REQ-003",
                status=RequirementStatus.MISSING,
                source_text=None,
                clarification_needed=True,
            ),
        ]
        with pytest.raises(ValidationError, match="Inconsistent requirement counts"):
            AnalysisResponse(
                original_request="Sample client request.",
                requirements=requirements,
                **counts,
            )

    def test_negative_count_rejected(self) -> None:
        with pytest.raises(ValidationError):
            AnalysisResponse(
                original_request="Sample client request.",
                requirements=[],
                total_requirements=-1,
                confirmed_count=0,
                unclear_count=0,
                missing_count=0,
            )


class TestFutureOutputModels:
    """Tests for ProjectBrief, DeliverableItem, and ClarificationQuestion contracts."""

    def test_project_brief_valid_and_editable_defaults(self) -> None:
        brief = ProjectBrief(
            title="Client Portal MVP",
            summary="Web portal for tracking client deliverables and feedback.",
            objectives=["Centralize client requirements"],
            scope_in=["Authentication", "Requirements table"],
            scope_out=["Mobile native app"],
            target_users=["Project Managers"],
            constraints=["Launch in 4 weeks"],
            assumptions=["English-only UI for MVP"],
        )
        assert brief.title == "Client Portal MVP"
        assert brief.objectives == ["Centralize client requirements"]

    def test_project_brief_rejects_empty_title(self) -> None:
        with pytest.raises(ValidationError):
            ProjectBrief(title="  ", summary="Valid summary.")

    def test_deliverable_item_valid(self) -> None:
        item = DeliverableItem(
            id="DEL-001",
            title="Requirements Classifier API",
            description="REST endpoint accepting raw client text and returning classified requirements.",
            category="Backend",
            related_requirement_ids=["REQ-001", "REQ-002"],
        )
        assert item.completed is False
        assert item.category == "Backend"

    def test_clarification_question_valid_and_invalid_priority_rejected(self) -> None:
        question = ClarificationQuestion(
            id="CLR-001",
            question="What response time target is expected for dashboard loading?",
            priority=ClarificationPriority.HIGH,
            reason="Needed to define performance acceptance criteria.",
            related_requirement_ids=["REQ-002"],
        )
        assert question.priority == ClarificationPriority.HIGH
        assert question.answered is False
        assert question.answer is None

        with pytest.raises(ValidationError):
            ClarificationQuestion.model_validate(
                {
                    "id": "CLR-002",
                    "question": "Which cloud provider?",
                    "priority": "URGENT",
                    "reason": "Deployment planning.",
                }
            )
