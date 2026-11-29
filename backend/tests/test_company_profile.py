"""Unit tests for company profile repository upsert and route updates."""

from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from api.routes.company import update_company_profile
from models import Company
from repositories.company_repo import CompanyRepository
from schemas.job_schema import CompanyProfilePayload
from schemas.user_schema import UserModel, UserRole
from services.multi_tenancy.tenant_cleanup import cleanup_logo_file


class _FakeSession:
    def __init__(self, existing=None):
        self.existing = existing
        self.added = []
        self.committed = False
        self.refreshed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def execute(self, stmt):
        res = MagicMock()
        res.scalar_one_or_none.return_value = self.existing
        return res

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.committed = True

    async def refresh(self, obj):
        self.refreshed = True


@pytest.mark.asyncio
async def test_company_repo_upsert_creates_new_company_without_duplicate_kwarg():
    fake_session = _FakeSession(existing=None)
    repo = CompanyRepository(session_factory=lambda: fake_session)

    saved = await repo.upsert(
        "tenant-123",
        {
            "company_name": "Acme Corp",
            "tagline": "Build fast",
            "location": "Remote",
            "perks": ["Health"],
        },
    )

    assert fake_session.committed is True
    assert fake_session.refreshed is True
    assert len(fake_session.added) == 1
    created = fake_session.added[0]
    assert isinstance(created, Company)
    assert created.tenant_id == "tenant-123"
    assert created.company_name == "Acme Corp"
    assert saved["company_name"] == "Acme Corp"


@pytest.mark.asyncio
async def test_company_repo_upsert_updates_existing_company():
    existing = Company(id="comp-1", tenant_id="tenant-123", company_name="Old Name")
    fake_session = _FakeSession(existing=existing)
    repo = CompanyRepository(session_factory=lambda: fake_session)

    saved = await repo.upsert(
        "tenant-123",
        {"company_name": "New Name", "tagline": "Updated"},
    )

    assert fake_session.committed is True
    assert existing.company_name == "New Name"
    assert existing.tagline == "Updated"
    assert saved["company_name"] == "New Name"


@pytest.mark.asyncio
async def test_cleanup_logo_file_handles_cloudinary_and_ignores_non_cloudinary():
    assert await cleanup_logo_file(None) is False
    assert await cleanup_logo_file("data:image/png;base64,abc") is False
    assert await cleanup_logo_file("https://example.com/logo.png") is False

    with patch("services.cloudinary_service.extract_public_id_from_url", return_value="company_logos/old_logo") as mock_extract, \
         patch("services.cloudinary_service.delete_file", new_callable=AsyncMock) as mock_delete:
        ok = await cleanup_logo_file("https://res.cloudinary.com/demo/image/upload/v1/company_logos/old_logo.png")

    assert ok is True
    mock_extract.assert_called_once()
    mock_delete.assert_awaited_once_with("company_logos/old_logo", resource_type="image")


@pytest.mark.asyncio
async def test_update_company_profile_cleans_up_old_logo_without_import_error():
    user = UserModel(
        id="user-1",
        email="exec@acme.com",
        full_name="Exec User",
        role=UserRole.EXECUTIVE,
        roles=[UserRole.EXECUTIVE],
        tenant_id="tenant-123",
        company_name="Acme",
    )
    payload = CompanyProfilePayload(
        company_name="Acme Updated",
        logo_url="https://example.com/new-logo.png",
    )

    company_repo = MagicMock()
    company_repo.get_by_tenant_id = AsyncMock(
        return_value={"tenant_id": "tenant-123", "logo_url": "https://res.cloudinary.com/demo/image/upload/v1/old.png"}
    )
    company_repo.upsert = AsyncMock(
        return_value={"tenant_id": "tenant-123", "company_name": "Acme Updated", "logo_url": "https://example.com/new-logo.png"}
    )
    job_repo = MagicMock()

    fake_pg_session = _FakeSession()
    with patch("services.multi_tenancy.tenant_cleanup.cleanup_logo_file", new_callable=AsyncMock) as mock_cleanup, \
         patch("config.db.get_pg_session_factory", return_value=lambda: fake_pg_session):
        resp = await update_company_profile(
            payload=payload,
            current_user=user,
            company_repo=company_repo,
            job_repo=job_repo,
        )

    assert resp["success"] is True
    assert resp["profile"]["company_name"] == "Acme Updated"
    mock_cleanup.assert_awaited_once_with("https://res.cloudinary.com/demo/image/upload/v1/old.png")
    assert fake_pg_session.committed is True
