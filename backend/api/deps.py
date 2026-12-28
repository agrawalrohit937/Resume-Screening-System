"""
Dependency Injection — Auth guards, DB access, service instances
"""

from datetime import datetime, timezone
from typing import Annotated, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from core.config import settings
from core.security import decode_token, verify_token_type
from schemas.user_schema import UserModel, UserRole
from repositories.user_repo import UserRepository
from repositories.resume_repo import ResumeRepository
from repositories.result_repo import ResultRepository
from repositories.otp_repo import OTPRepository
from repositories.copilot_repo import CopilotRepository
from repositories.job_repo import JobRepository
from repositories.application_repo import ApplicationRepository
from repositories.company_repo import CompanyRepository
from repositories.portfolio_repo import PortfolioRepository
from repositories.gamification_repo import GamificationRepository
from repositories.interview_kit_repo import InterviewKitRepository
from repositories.team_invite_repo import TeamInviteRepository
from repositories.certificate_repo import CertificateRepository
from repositories.analytics_repo import AnalyticsRepository
from services.parser_service import ParserService
from services.ai_interview_service import AIInterviewService
from services.github_service import GitHubService
from services.pdf_generator_service import PDFGeneratorService
from services.email_service import EmailService
from services.otp_service import OTPService
from services.token_service import TokenService
from services.interview_kit_service import InterviewKitService
from services.multi_tenancy.tenant_context import (
    set_current_tenant_id,
    set_platform_admin,
)

security = HTTPBearer(auto_error=False)


def _extract_roles(user: UserModel) -> set[str]:
    return {r.value if hasattr(r, "value") else str(r).lower() for r in (user.roles or [user.role])}


def _is_admin(user: UserModel) -> bool:
    return UserRole.PLATFORM_ADMIN.value in _extract_roles(user)


def _apply_tenant_context(user: UserModel, request: Request) -> None:
    is_root_admin = _is_admin(user)
    set_platform_admin(is_root_admin)
    if is_root_admin:
        header_tenant = request.headers.get("x-tenant-id") or request.headers.get("X-Tenant-ID")
        set_current_tenant_id(header_tenant or user.tenant_id or "default")
    else:
        set_current_tenant_id(user.tenant_id or "default")


# ─── Database ─────────────────────────────────────────────────────────────────
from config.db import get_db  # noqa: F401


# ─── Repositories ─────────────────────────────────────────────────────────────
def get_user_repo() -> UserRepository:
    return UserRepository()


def get_resume_repo() -> ResumeRepository:
    return ResumeRepository()


def get_result_repo() -> ResultRepository:
    return ResultRepository()


def get_otp_repo() -> OTPRepository:
    return OTPRepository()


def get_copilot_repo() -> CopilotRepository:
    return CopilotRepository()


def get_job_repo() -> JobRepository:
    return JobRepository()


def get_app_repo() -> ApplicationRepository:
    return ApplicationRepository()


def get_company_repo() -> CompanyRepository:
    return CompanyRepository()


def get_portfolio_repo() -> PortfolioRepository:
    return PortfolioRepository()


def get_gamification_repo() -> GamificationRepository:
    return GamificationRepository()


def get_interview_kit_repo() -> InterviewKitRepository:
    return InterviewKitRepository()


def get_team_invite_repo() -> TeamInviteRepository:
    return TeamInviteRepository()


def get_certificate_repo() -> CertificateRepository:
    return CertificateRepository()


def get_analytics_repo() -> AnalyticsRepository:
    return AnalyticsRepository()


# ─── Services ─────────────────────────────────────────────────────────────────
def get_parser_service() -> ParserService:
    return ParserService()


def get_interview_service() -> AIInterviewService:
    return AIInterviewService()


def get_github_service() -> GitHubService:
    return GitHubService()


def get_pdf_service() -> PDFGeneratorService:
    return PDFGeneratorService()


def get_email_service() -> EmailService:
    return EmailService()


def get_otp_service(
    otp_repo: OTPRepository = Depends(get_otp_repo),
    email_service: EmailService = Depends(get_email_service),
) -> OTPService:
    return OTPService(otp_repo, email_service)


def get_interview_kit_service(
    kit_repo: InterviewKitRepository = Depends(get_interview_kit_repo),
    app_repo: ApplicationRepository = Depends(get_app_repo),
) -> InterviewKitService:
    return InterviewKitService(kit_repo=kit_repo, app_repo=app_repo)


async def _check_and_apply_lazy_expiration(user: UserModel, user_repo: UserRepository) -> UserModel:
    """
    Lazy downgrade check: if a user's subscription has expired past its end date,
    immediately downgrade their record in PostgreSQL and update the in-memory UserModel.
    """
    if user.subscription_active and user.subscription_end_date:
        end_date = user.subscription_end_date
        if isinstance(end_date, str):
            try:
                end_date = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
            except Exception:
                end_date = None
        if isinstance(end_date, datetime):
            if end_date.tzinfo is None:
                end_date = end_date.replace(tzinfo=timezone.utc)
            else:
                end_date = end_date.astimezone(timezone.utc)
            now = datetime.now(timezone.utc)
            if now > end_date:
                updates = {
                    "plan": "free",
                    "subscription_active": False,
                    "subscription_status": "expired",
                    "subscription_end_date": None,
                    "plan_updated_at": now,
                }
                await user_repo.update(str(user.id), updates)
                user.plan = "free"
                user.subscription_active = False
                user.subscription_status = "expired"
                user.subscription_end_date = None
                user.plan_updated_at = now
    return user


# ─── Auth ─────────────────────────────────────────────────────────────────────

async def get_current_user(
    request: Request,
    credentials: Annotated[Optional[HTTPAuthorizationCredentials], Depends(security)],
    user_repo: UserRepository = Depends(get_user_repo),
) -> UserModel:

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication credentials",
    )

    token = None

    # 1. Header takes precedence if explicitly provided (API clients / Mobile / Swagger)
    if credentials:
        token = credentials.credentials
    # 2. Fallback to cookie (Web frontend)
    elif request.cookies.get("access_token"):
        token = request.cookies.get("access_token")

    if not token:
        raise credentials_exception

    payload = decode_token(token)

    if not payload or not verify_token_type(payload, "access"):
        raise credentials_exception

    # Check JTI revocation denylist
    jti = payload.get("jti")
    if jti and await TokenService.is_jti_revoked(jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked",
        )

    user_id = payload.get("sub")
    if not user_id:
        raise credentials_exception

    user = await user_repo.get_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.status != "active":
        raise HTTPException(
            status_code=403,
            detail=f"Account is {user.status}. Contact support.",
        )

    _apply_tenant_context(user, request)

    # Lazy subscription expiration check
    user = await _check_and_apply_lazy_expiration(user, user_repo)

    # 🏢 Company subscription inheritance:
    # If this user belongs to a company/tenant and doesn't have an individual active subscription,
    # inherit the company's active subscription if the company executive upgraded the tenant!
    if user.tenant_id and user.tenant_id != "default" and not user.subscription_active:
        try:
            from config.db import get_pg_session_factory
            from sqlalchemy import select
            from models.tables import Subscription, User as UserModelTable
            async with get_pg_session_factory()() as session:
                sponsor_stmt = (
                    select(Subscription)
                    .join(UserModelTable, UserModelTable.id == Subscription.user_id)
                    .where(
                        UserModelTable.tenant_id == user.tenant_id,
                        Subscription.is_active == True,
                        Subscription.end_date > datetime.now(timezone.utc),
                    )
                    .order_by(Subscription.end_date.desc())
                    .limit(1)
                )
                active_sponsor = (await session.execute(sponsor_stmt)).scalar_one_or_none()
                if active_sponsor:
                    user.plan = active_sponsor.plan or "recruiter_pro"
                    user.subscription_active = True
                    user.subscription_status = "active"
                    user.subscription_start_date = active_sponsor.start_date
                    user.subscription_end_date = active_sponsor.end_date
        except Exception:
            pass

    return user


async def get_optional_current_user(
    request: Request,
    credentials: Annotated[Optional[HTTPAuthorizationCredentials], Depends(security)],
    user_repo: UserRepository = Depends(get_user_repo),
) -> Optional[UserModel]:
    """
    Optional authentication guard: returns the UserModel if a valid Bearer token
    or cookie is present and user is active, otherwise returns None without raising 401.
    """
    token = None
    if credentials:
        token = credentials.credentials
    elif request.cookies.get("access_token"):
        token = request.cookies.get("access_token")

    if not token:
        return None

    try:
        payload = decode_token(token)
        if not payload or not verify_token_type(payload, "access"):
            return None

        if payload.get("jti") and await TokenService.is_jti_revoked(payload.get("jti")):
            return None

        user_id = payload.get("sub")
        if not user_id:
            return None

        user = await user_repo.get_by_id(user_id)
        if not user or user.status != "active":
            return None

        _apply_tenant_context(user, request)

        user = await _check_and_apply_lazy_expiration(user, user_repo)

        return user
    except Exception:
        return None
        

# ─── Role Guards ──────────────────────────────────────────────────────────────

def get_admin_user(current_user: UserModel = Depends(get_current_user)) -> UserModel:
    if not _is_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return current_user


def get_recruiter_or_admin(current_user: UserModel = Depends(get_current_user)) -> UserModel:
    user_roles = _extract_roles(current_user)
    allowed = {"recruiter", UserRole.PLATFORM_ADMIN.value, "executive", "exec"}
    if not user_roles.intersection(allowed):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Recruiter access required")
    return current_user
    

# ─── Subscription Plan Guards ────────────────────────────────────────────────
_TIER_LEVELS = {"free": 0, "pro": 1, "premium": 2}

def require_plan(min_tier: str):
    """Route guard ensuring an active subscription >= `min_tier` ('free' < 'pro' < 'premium')."""
    min_level = _TIER_LEVELS.get((min_tier or "free").strip().lower(), 1)

    async def _plan_guard(current_user: UserModel = Depends(get_current_user)) -> UserModel:
        if min_level == 0 or _is_admin(current_user):
            return current_user

        user_level = _TIER_LEVELS.get((current_user.plan or "free").strip().lower(), 0)
        if not current_user.subscription_active or user_level < min_level:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Subscription required. This feature requires an active '{min_tier}' plan.",
            )

        return current_user

    return _plan_guard