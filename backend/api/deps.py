"""
Dependency Injection — Auth guards, DB access, service instances
"""

from datetime import datetime, timezone
from typing import Annotated, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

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


def _is_admin(user: UserModel) -> bool:
    return user.role == UserRole.PLATFORM_ADMIN


def _apply_tenant_context(user: UserModel) -> None:
    set_platform_admin(_is_admin(user))
    set_current_tenant_id(user.tenant_id or "default")


# ─── Database ─────────────────────────────────────────────────────────────────
from config.db import get_db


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


# ─── Auth ─────────────────────────────────────────────────────────────────────

def _extract_bearer_or_cookie_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials],
) -> Optional[str]:
    if credentials:
        return credentials.credentials
    return request.cookies.get("access_token")


async def _resolve_active_user(token: str, user_repo: UserRepository) -> UserModel:
    payload = decode_token(token)
    if not payload or not verify_token_type(payload, "access") or not payload.get("sub"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired authentication credentials")

    jti = payload.get("jti")
    if jti and await TokenService.is_jti_revoked(jti):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token has been revoked")

    user = await user_repo.get_by_id(payload["sub"])
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    if user.status != "active":
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Account is {user.status}. Contact support.")

    _apply_tenant_context(user)
    return user


async def get_current_user(
    request: Request,
    credentials: Annotated[Optional[HTTPAuthorizationCredentials], Depends(security)],
    user_repo: UserRepository = Depends(get_user_repo),
) -> UserModel:
    token = _extract_bearer_or_cookie_token(request, credentials)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication credentials",
        )

    user = await _resolve_active_user(token, user_repo)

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
    token = _extract_bearer_or_cookie_token(request, credentials)
    if not token:
        return None

    try:
        return await _resolve_active_user(token, user_repo)
    except Exception:
        return None
        

# ─── Role Guards ──────────────────────────────────────────────────────────────

def get_admin_user(current_user: UserModel = Depends(get_current_user)) -> UserModel:
    if not _is_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return current_user


def get_recruiter_or_admin(current_user: UserModel = Depends(get_current_user)) -> UserModel:
    if not current_user.has_role(UserRole.RECRUITER, UserRole.EXECUTIVE):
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
        is_expired = bool(current_user.subscription_end_date and current_user.subscription_end_date < datetime.now(timezone.utc))
        if not current_user.subscription_active or is_expired or user_level < min_level:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Subscription required. This feature requires an active '{min_tier}' plan.",
            )

        return current_user

    return _plan_guard