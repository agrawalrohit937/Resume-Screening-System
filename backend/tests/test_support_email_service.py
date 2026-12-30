from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from schemas.support_schema import SupportTicketModel
from repositories.support_ticket_repo import SupportTicketRepository
from services.support_service import SupportService
from core.config import settings


class DummyTicketRepo:
    def __init__(self):
        self.created_payload = None

    async def create(self, ticket_data: dict) -> SupportTicketModel:
        self.created_payload = ticket_data
        return SupportTicketModel(id="doc-ticket-id", **ticket_data)


@pytest.mark.asyncio
async def test_support_ticket_creation_saves_with_utc_timestamp():
    ticket_repo = DummyTicketRepo()
    service = SupportService(ticket_repo, SimpleNamespace(), SimpleNamespace())
    user = SimpleNamespace(
        id="user-1",
        email="user@example.com",
        full_name="Jane Doe",
        plan="premium",
        subscription_active=True,
        plan_updated_at=None,
        total_resumes=0,
        total_ats_checks=0,
        role="candidate",
    )

    result = await service.create_ticket(
        user=user,
        category="bug",
        subject="Support save test",
        description="Please help",
        metadata={"browser": "Chrome", "os": "Windows", "current_url": "http://localhost/support"},
    )

    assert ticket_repo.created_payload is not None
    assert result["ticket"]["ticket_id"]
    assert result["ticket"]["created_at"].tzinfo is not None
    assert result["ticket"]["created_at"].utcoffset() == timezone.utc.utcoffset(result["ticket"]["created_at"])


def test_support_ticket_repo_normalizes_naive_datetimes_to_utc():
    repo = SupportTicketRepository(SimpleNamespace(support_tickets=SimpleNamespace()))
    normalized = repo._serialize(
        {
            "id": 123,
            "created_at": datetime(2026, 7, 21, 9, 0, 0),
            "messages": [
                {
                    "created_at": datetime(2026, 7, 21, 9, 15, 0),
                    "body": "Hello",
                }
            ],
        }
    )

    assert normalized["id"] == "123"
    assert normalized["created_at"].tzinfo is not None
    assert normalized["messages"][0]["created_at"].tzinfo is not None


def test_email_settings_are_loaded_from_env_file():
    assert settings.BREVO_API_KEY
    assert settings.MAIL_FROM_NAME == "CareerShala"
    assert settings.SUPPORT_EMAIL == "support@careershala.tech"
    assert settings.ADMIN_EMAIL == "admin@careershala.tech"
    assert settings.CAREERS_EMAIL == "careers@careershala.tech"
    assert settings.INFO_EMAIL == "info@careershala.tech"


@pytest.mark.asyncio
async def test_career_application_routes_to_careers_inbox(monkeypatch):
    from services.email_service import EmailService

    captured_call = {}

    async def fake_send_brevo(self, **kwargs):
        captured_call.update(kwargs)
        return {"sent": True, "message_id": "test-msg-id"}

    monkeypatch.setattr(EmailService, "_send_brevo_email", fake_send_brevo)

    service = EmailService()
    res = await service.send_career_application(
        applicant_name="Alice Smith",
        applicant_email="alice@example.com",
        role_title="Lead AI Engineer",
        portfolio_url="https://github.com/alice",
        cover_letter="Passionate about AI",
    )

    assert res["sent"] is True
    assert captured_call["to_email"] == "careers@careershala.tech"
    assert captured_call["to_name"] == "CareerShala Hiring Team"
    assert captured_call["reply_to_email"] == "alice@example.com"
    assert captured_call["reply_to_name"] == "Alice Smith"
