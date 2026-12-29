"""
Pydantic v2 Schemas — User Auth & Profile
"""

from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, EmailStr, Field, ConfigDict, computed_field, field_validator, model_validator


# ─── User Enums & Roles ───────────────────────────────────────────────────────
class UserRole(str, Enum):
    PLATFORM_ADMIN = "platform_admin"
    EXECUTIVE = "executive"
    RECRUITER = "recruiter"
    INTERVIEWER = "interviewer"
    CANDIDATE = "candidate"


ENTERPRISE_ROLES = {
    UserRole.PLATFORM_ADMIN,
    UserRole.EXECUTIVE,
    UserRole.RECRUITER,
    UserRole.INTERVIEWER,
}


class UserStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"
    PENDING_VERIFICATION = "pending_verification"


class AuthProvider(str, Enum):
    EMAIL = "email"
    GOOGLE = "google"
    LINKEDIN = "linkedin"
    GITHUB = "github"


class UserBase(BaseModel):
    """Shared public user fields inherited by both UserModel and UserPublicResponse."""
    full_name: str
    role: UserRole = UserRole.CANDIDATE
    status: UserStatus = UserStatus.ACTIVE
    tenant_id: Optional[str] = Field(default=None, description="Multi-tenant organization identifier")

    plan: str = "free"
    subscription_active: bool = False
    subscription_status: str = "expired"
    subscription_start_date: Optional[datetime] = None
    subscription_end_date: Optional[datetime] = None

    profile_picture: Optional[str] = None
    phone: Optional[str] = None
    linkedin_url: Optional[str] = None
    github_username: Optional[str] = None
    total_resumes: int = 0
    total_ats_checks: int = 0
    last_login: Optional[datetime] = None

    provider: AuthProvider = AuthProvider.EMAIL
    email_verified: bool = False
    auth_methods: List[str] = Field(default_factory=list)
    last_login_method: Optional[str] = None
    linked_accounts: Dict[str, Any] = Field(default_factory=dict)

    college: Optional[str] = None
    degree: Optional[str] = None
    graduation_year: Optional[int] = None
    location: Optional[str] = None
    bio: Optional[str] = None
    github_url: Optional[str] = None
    portfolio_url: Optional[str] = None
    portfolio_slug: Optional[str] = None
    is_portfolio_published: bool = False
    profile_resume_url: Optional[str] = None
    profile_resume_name: Optional[str] = None


class UserModel(UserBase):
    """Domain DTO for User."""
    model_config = ConfigDict(populate_by_name=True, arbitrary_types_allowed=True, from_attributes=True, validate_assignment=True)

    id: Optional[str] = Field(default=None)
    email: EmailStr
    hashed_password: Optional[str] = None

    is_invited_staff: bool = False
    invited_by: Optional[str] = None
    company_name: Optional[str] = None
    plan_updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    profile_picture_public_id: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    refresh_token: Optional[str] = None

    gmail_access_token: Optional[str] = None
    gmail_refresh_token: Optional[str] = None
    gmail_token_expiry: Optional[datetime] = None

    @property
    def roles(self) -> List[UserRole]:
        if self.role in (UserRole.RECRUITER, UserRole.INTERVIEWER):
            return [self.role, UserRole.CANDIDATE]
        return [self.role]

    @property
    def user_roles(self) -> set:
        return {r.value for r in self.roles}

    def has_role(self, *role_names: UserRole) -> bool:
        if self.role == UserRole.PLATFORM_ADMIN:
            return True
        return bool(set(self.roles).intersection(role_names))

    @property
    def display_picture(self) -> Optional[str]:
        if self.profile_picture:
            return self.profile_picture
        if self.linked_accounts:
            for provider_name in ["google", "linkedin", "github"]:
                provider_data = self.linked_accounts.get(provider_name)
                if isinstance(provider_data, dict) and provider_data.get("picture"):
                    return provider_data["picture"]
        return None

    @property
    def profile_completion_percent(self) -> int:
        fields = [
            self.full_name, self.phone, self.college, self.degree,
            self.graduation_year, self.location, self.bio,
            self.linkedin_url, self.github_url, self.portfolio_url,
            self.display_picture,
        ]
        filled = sum(bool(f) for f in fields)
        return round((filled / len(fields)) * 100)


# ─── Request Schemas ──────────────────────────────────────────────────────────
class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=100)
    role: UserRole = UserRole.CANDIDATE
    company_name: Optional[str] = Field(default=None, description="Company name for enterprise onboarding")

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        if not any(c.isupper() for c in v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one digit")
        if not any(c in "!@#$%^&*()_+-=[]{}|;':\",./<>?" for c in v):
            raise ValueError("Password must contain at least one special character")
        return v

    @field_validator("role")
    @classmethod
    def allow_public_signup_roles(cls, v: UserRole) -> UserRole:
        if v not in (UserRole.CANDIDATE, UserRole.EXECUTIVE):
            raise ValueError("Public signup only allows 'candidate' or 'executive' roles.")
        return v

class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    role: Optional[UserRole] = None


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


class UpdateProfileRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    full_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    phone: Optional[str] = None
    linkedin_url: Optional[str] = None
    github_username: Optional[str] = None
    profile_picture: Optional[str] = None
    college: Optional[str] = None
    degree: Optional[str] = None
    graduation_year: Optional[int] = Field(default=None, ge=1950, le=2100)
    location: Optional[str] = None
    bio: Optional[str] = Field(default=None, max_length=500)
    github_url: Optional[str] = None
    portfolio_url: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def empty_to_none(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        return {k: (None if isinstance(v, str) and v.strip() in ("", "null") else v) for k, v in data.items()}

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, v: Optional[str]) -> Optional[str]:
        if v and not re.fullmatch(r"\+?\d{7,15}", re.sub(r"[\s\-()]", "", v)):
            raise ValueError("Please enter a valid phone number (7–15 digits).")
        return v

    @field_validator("linkedin_url", "github_url", "portfolio_url")
    @classmethod
    def validate_profile_urls(cls, v: Optional[str]) -> Optional[str]:
        if v and not re.match(r"^https://[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}(/.*)?$", v):
            raise ValueError("Please enter a valid HTTPS URL (starting with https://).")
        return v


# ─── Response Schemas ─────────────────────────────────────────────────────────
class UserPublicResponse(UserBase):
    id: str
    email: str
    created_at: datetime
    plan_updated_at: Optional[datetime] = None

    display_picture: Optional[str] = None
    profile_completion_percent: int = 0
    has_password: bool = False

    @computed_field
    @property
    def roles(self) -> List[UserRole]:
        if self.role in (UserRole.RECRUITER, UserRole.INTERVIEWER):
            return [self.role, UserRole.CANDIDATE]
        return [self.role]


class SetPrimaryResumeRequest(BaseModel):
    """Payload for setting a resume as the primary profile resume."""
    resume_url: str
    resume_name: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserPublicResponse


class MessageResponse(BaseModel):
    success: bool = True
    message: str