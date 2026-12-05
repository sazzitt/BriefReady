"""Mocked unit tests for BriefReady classification boundaries and prompt rules."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.main import create_application
from app.schemas.requirement import ClientRequest, RequirementStatus
from app.services import analysis_service as analysis_service_module
from app.services.groq_analyzer import BRIEFREADY_SYSTEM_PROMPT, GroqAIAnalyzer


def _mock_client(payload: dict[str, object]) -> SimpleNamespace:
    completion = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))]
    )
    return SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(create=AsyncMock(return_value=completion))
        ),
        close=AsyncMock(),
    )


class TestSystemPromptClassificationRules:
    """Verify BRIEFREADY_SYSTEM_PROMPT encodes the refined classification rules."""

    def test_prompt_defines_confirmed_unclear_missing_and_undecided_distinction(self) -> None:
        prompt = BRIEFREADY_SYSTEM_PROMPT
        assert "CONFIRMED:" in prompt
        assert "UNCLEAR:" in prompt
        assert "MISSING:" in prompt
        assert "I have not decided the deadline yet." in prompt
        assert "I want a modern-looking website." in prompt
        assert "My budget is around ₹25,000." in prompt
        assert "I may need payment integration." in prompt
        assert "I want good performance." in prompt
        assert "Never classify a topic as MISSING merely because its exact value is unavailable or undecided" in prompt
        assert "clarification_needed to true" in prompt
        assert "source_text to null" in prompt


class TestClassificationBoundaries:
    """Mocked tests verifying all seven classification boundary cases."""

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        (
            "original_text",
            "req_title",
            "req_description",
            "expected_status",
            "expected_source",
            "expected_clarification",
        ),
        [
            (
                "I have not decided the deadline yet.",
                "Project Deadline",
                "Client mentioned the deadline but has not decided on a date yet.",
                RequirementStatus.UNCLEAR,
                "I have not decided the deadline yet.",
                True,
            ),
            (
                "The deadline is next Friday.",
                "Project Deadline",
                "Project must be delivered by next Friday.",
                RequirementStatus.CONFIRMED,
                "The deadline is next Friday.",
                False,
            ),
            (
                "I need a portfolio website with a photo gallery.",
                "Project Deadline",
                "Target delivery deadline was not mentioned anywhere in the request.",
                RequirementStatus.MISSING,
                None,
                True,
            ),
            (
                "My budget is around ₹25,000.",
                "Project Budget",
                "Budget is stated approximately around ₹25,000 and needs exact confirmation.",
                RequirementStatus.UNCLEAR,
                "My budget is around ₹25,000.",
                True,
            ),
            (
                "I may need payment integration.",
                "Payment Integration",
                "Payment integration was mentioned tentatively and needs confirmation.",
                RequirementStatus.UNCLEAR,
                "I may need payment integration.",
                True,
            ),
            (
                "I need a portfolio website with a contact form.",
                "Payment Integration",
                "Online payment integration was not mentioned anywhere in the request.",
                RequirementStatus.MISSING,
                None,
                True,
            ),
            (
                "I need a contact form.",
                "Contact Form",
                "Website must include a contact form for visitor inquiries.",
                RequirementStatus.CONFIRMED,
                "I need a contact form.",
                False,
            ),
        ],
    )
    async def test_classification_boundary_cases(
        self,
        original_text: str,
        req_title: str,
        req_description: str,
        expected_status: RequirementStatus,
        expected_source: str | None,
        expected_clarification: bool,
    ) -> None:
        payload = {
            "original_request": original_text,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": req_title,
                    "description": req_description,
                    "status": expected_status.value,
                    "source_text": expected_source,
                    "clarification_needed": expected_clarification,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1 if expected_status == RequirementStatus.CONFIRMED else 0,
            "unclear_count": 1 if expected_status == RequirementStatus.UNCLEAR else 0,
            "missing_count": 1 if expected_status == RequirementStatus.MISSING else 0,
        }
        mock_client = _mock_client(payload)
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_boundary_key", client=mock_client)

        result = await analyzer.analyze_request(ClientRequest(original_text=original_text))

        assert result.original_request == original_text
        assert result.total_requirements == 1
        req = result.requirements[0]
        assert req.status == expected_status
        assert req.source_text == expected_source
        assert req.clarification_needed is expected_clarification

        sent_messages = mock_client.chat.completions.create.await_args.kwargs["messages"]
        assert sent_messages[0]["role"] == "system"
        assert sent_messages[0]["content"] == BRIEFREADY_SYSTEM_PROMPT

    def test_end_to_end_mixed_boundaries_preserve_contract_and_cors(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        submitted = (
            "I need a contact form. "
            "My budget is around ₹25,000. "
            "I have not decided the deadline yet."
        )
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Contact Form",
                    "description": "Include a visitor contact form.",
                    "status": "CONFIRMED",
                    "source_text": "I need a contact form.",
                    "clarification_needed": False,
                },
                {
                    "id": "REQ-002",
                    "title": "Project Budget",
                    "description": "Approximate budget around ₹25,000 requires confirmation.",
                    "status": "UNCLEAR",
                    "source_text": "My budget is around ₹25,000.",
                    "clarification_needed": True,
                },
                {
                    "id": "REQ-003",
                    "title": "Project Deadline",
                    "description": "Deadline was mentioned but not yet decided.",
                    "status": "UNCLEAR",
                    "source_text": "I have not decided the deadline yet.",
                    "clarification_needed": True,
                },
                {
                    "id": "REQ-004",
                    "title": "Hosting Environment",
                    "description": "Hosting preference was not mentioned.",
                    "status": "MISSING",
                    "source_text": None,
                    "clarification_needed": True,
                },
            ],
            "total_requirements": 4,
            "confirmed_count": 1,
            "unclear_count": 2,
            "missing_count": 1,
        }

        mock_client = _mock_client(payload)
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_boundary_e2e_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_client)
        analysis_service_module.clear_cached_analyzers()

        with TestClient(create_application()) as test_client:
            resp = test_client.post(
                "/api/v1/analyze",
                headers={"Origin": "http://localhost:5173"},
                json={"original_text": submitted},
            )

        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
        body = resp.json()
        assert body["original_request"] == submitted
        assert body["total_requirements"] == 4
        assert body["confirmed_count"] == 1
        assert body["unclear_count"] == 2
        assert body["missing_count"] == 1
        assert body["requirements"][3]["source_text"] is None
        analysis_service_module.clear_cached_analyzers()
