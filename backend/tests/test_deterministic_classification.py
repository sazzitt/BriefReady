"""Automated tests for deterministic clarification_needed validation."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.exceptions import AIProviderError
from app.main import create_application
from app.schemas.requirement import ClientRequest, RequirementStatus
from app.services import analysis_service as analysis_service_module
from app.services.groq_analyzer import GroqAIAnalyzer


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


class TestDeterministicClarificationConsistency:
    """Verify clarification_needed is deterministically aligned with status."""

    @pytest.mark.anyio
    async def test_confirmed_with_clarification_true_corrected_to_false(self) -> None:
        submitted = "I need a contact form on my website."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Contact Form",
                    "description": "Include a contact form.",
                    "status": "CONFIRMED",
                    "source_text": "I need a contact form",
                    "clarification_needed": True,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_key", client=_mock_client(payload))
        result = await analyzer.analyze_request(ClientRequest(original_text=submitted))

        assert result.requirements[0].status == RequirementStatus.CONFIRMED
        assert result.requirements[0].clarification_needed is False
        assert result.confirmed_count == 1

    @pytest.mark.anyio
    async def test_unclear_with_clarification_false_corrected_to_true(self) -> None:
        submitted = "I have not decided the deadline yet."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Project Deadline",
                    "description": "Deadline is undecided.",
                    "status": "UNCLEAR",
                    "source_text": "I have not decided the deadline yet.",
                    "clarification_needed": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 0,
            "unclear_count": 1,
            "missing_count": 0,
        }
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_key", client=_mock_client(payload))
        result = await analyzer.analyze_request(ClientRequest(original_text=submitted))

        assert result.requirements[0].status == RequirementStatus.UNCLEAR
        assert result.requirements[0].clarification_needed is True
        assert result.unclear_count == 1

    @pytest.mark.anyio
    async def test_missing_with_clarification_false_corrected_to_true(self) -> None:
        submitted = "Build a portfolio website with a photo gallery."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Hosting Environment",
                    "description": "Hosting provider was not mentioned.",
                    "status": "MISSING",
                    "source_text": None,
                    "clarification_needed": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 0,
            "unclear_count": 0,
            "missing_count": 1,
        }
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_key", client=_mock_client(payload))
        result = await analyzer.analyze_request(ClientRequest(original_text=submitted))

        assert result.requirements[0].status == RequirementStatus.MISSING
        assert result.requirements[0].source_text is None
        assert result.requirements[0].clarification_needed is True
        assert result.missing_count == 1

    @pytest.mark.anyio
    async def test_aligned_values_for_all_three_statuses_preserved(self) -> None:
        submitted = "I need a contact form and a modern design."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Contact Form",
                    "description": "Include a contact form.",
                    "status": "CONFIRMED",
                    "source_text": "I need a contact form",
                    "clarification_needed": False,
                },
                {
                    "id": "REQ-002",
                    "title": "Visual Design",
                    "description": "Modern design criteria unspecified.",
                    "status": "UNCLEAR",
                    "source_text": "a modern design",
                    "clarification_needed": True,
                },
                {
                    "id": "REQ-003",
                    "title": "Project Deadline",
                    "description": "Deadline omitted.",
                    "status": "MISSING",
                    "source_text": None,
                    "clarification_needed": True,
                },
            ],
            "total_requirements": 3,
            "confirmed_count": 1,
            "unclear_count": 1,
            "missing_count": 1,
        }
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_key", client=_mock_client(payload))
        result = await analyzer.analyze_request(ClientRequest(original_text=submitted))

        assert [(r.status, r.clarification_needed) for r in result.requirements] == [
            (RequirementStatus.CONFIRMED, False),
            (RequirementStatus.UNCLEAR, True),
            (RequirementStatus.MISSING, True),
        ]
        assert result.original_request == submitted

    @pytest.mark.anyio
    async def test_invalid_source_text_still_rejected_even_with_inconsistent_flag(self) -> None:
        submitted = "I need a contact form."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Blockchain Payments",
                    "description": "Support crypto checkout.",
                    "status": "CONFIRMED",
                    "source_text": "Must integrate Solana Pay",
                    "clarification_needed": True,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 1,
            "unclear_count": 0,
            "missing_count": 0,
        }
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_key", client=_mock_client(payload))

        with pytest.raises(AIProviderError, match="ungrounded source evidence"):
            await analyzer.analyze_request(ClientRequest(original_text=submitted))

    @pytest.mark.anyio
    async def test_missing_with_non_null_source_text_still_rejected(self) -> None:
        submitted = "I need a contact form."
        payload = {
            "original_request": submitted,
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Deadline",
                    "description": "No deadline provided.",
                    "status": "MISSING",
                    "source_text": "I need a contact form.",
                    "clarification_needed": False,
                }
            ],
            "total_requirements": 1,
            "confirmed_count": 0,
            "unclear_count": 0,
            "missing_count": 1,
        }
        analyzer = GroqAIAnalyzer(api_key="gsk_mock_key", client=_mock_client(payload))

        with pytest.raises(AIProviderError, match="missing requirement"):
            await analyzer.analyze_request(ClientRequest(original_text=submitted))

    def test_endpoint_corrects_clarification_flags_preserving_api_contract(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        submitted = "Build a contact form. Make it fast."
        payload = {
            "original_request": "Paraphrased contact form.",
            "requirements": [
                {
                    "id": "REQ-001",
                    "title": "Contact Form",
                    "description": "Provide a contact form.",
                    "status": "CONFIRMED",
                    "source_text": "Build a contact form.",
                    "clarification_needed": True,
                },
                {
                    "id": "REQ-002",
                    "title": "Performance",
                    "description": "Speed target is vague.",
                    "status": "UNCLEAR",
                    "source_text": "Make it fast.",
                    "clarification_needed": False,
                },
                {
                    "id": "REQ-003",
                    "title": "Deadline",
                    "description": "Deadline not mentioned.",
                    "status": "MISSING",
                    "source_text": None,
                    "clarification_needed": False,
                },
            ],
            "total_requirements": 3,
            "confirmed_count": 1,
            "unclear_count": 1,
            "missing_count": 1,
        }
        mock_client = _mock_client(payload)
        monkeypatch.setattr(
            analysis_service_module.settings,
            "groq_api_key",
            SecretStr("gsk_mock_contract_key"),
        )
        monkeypatch.setattr("app.services.groq_analyzer.AsyncGroq", lambda **kwargs: mock_client)
        analysis_service_module.clear_cached_analyzers()

        with TestClient(create_application()) as test_client:
            resp = test_client.post("/api/v1/analyze", json={"original_text": submitted})

        assert resp.status_code == 200
        body = resp.json()
        assert set(body.keys()) == {
            "original_request",
            "requirements",
            "total_requirements",
            "confirmed_count",
            "unclear_count",
            "missing_count",
        }
        assert body["original_request"] == submitted
        assert body["total_requirements"] == 3
        assert body["confirmed_count"] == 1
        assert body["unclear_count"] == 1
        assert body["missing_count"] == 1
        assert body["requirements"][0]["status"] == "CONFIRMED"
        assert body["requirements"][0]["clarification_needed"] is False
        assert body["requirements"][1]["status"] == "UNCLEAR"
        assert body["requirements"][1]["clarification_needed"] is True
        assert body["requirements"][2]["status"] == "MISSING"
        assert body["requirements"][2]["clarification_needed"] is True
        assert body["requirements"][2]["source_text"] is None
