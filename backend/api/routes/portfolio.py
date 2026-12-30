from config.db import get_pg_session_factory
from sqlalchemy import select
from models.tables import User, Resume
"""
Portfolio API Routes — Resume auto-parsing, AI enhancer, portfolio CRUD, analytics, and contact relay
"""

from datetime import datetime, timezone
from typing import Optional
import re
import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, Request, Query, status
from pydantic import BaseModel
import structlog

from api.deps import security, get_current_user, require_plan, get_portfolio_repo, get_user_repo
from repositories.portfolio_repo import PortfolioRepository
from repositories.user_repo import UserRepository
from core.config import settings
from core.rate_limiter import rate_limit
from core.security import decode_token
from core.llm_client import groq_key_pool
from schemas.portfolio_schema import PortfolioProfileModel
from services.portfolio_service import (
    categorize_skills,
    sanitize_portfolio_skills,
    parse_resume_to_portfolio_data,
    extract_all_projects,
    extract_all_experience,
    extract_all_education,
    ai_extract_portfolio_from_resume,
    build_or_sync_user_portfolio,
)
from services.cloudinary_service import upload_profile_picture
from services.document_parser_service import document_parser

logger = structlog.get_logger(__name__)

router = APIRouter(tags=["Portfolio Generator"])


def _authenticated_user_id(current_user) -> str:
    return str(getattr(current_user, "id", None) or current_user["id"])


# ─── Helper to optionally get current user ID ─────────────────────────────────
async def get_optional_user(credentials=Depends(security)):
    if not credentials:
        return None
    try:
        payload = decode_token(credentials.credentials)
        user_id = payload.get("sub")
        return user_id
    except Exception:
        return None


# ─── 1. Resume Parsing & Hybrid Extraction ────────────────────────────────────
@router.post("/parse-resume", summary="Extract structured data and categorized skills from PDF")
async def parse_resume_for_portfolio(
    file: UploadFile = File(...),
    current_user=Depends(get_current_user),
):
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF resume documents are supported."
        )
    try:
        content = await file.read()
        if not content or len(content) > 10 * 1024 * 1024:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Resume PDF must be smaller than 10 MB.",
            )
        
        # 1. Extract raw text with DocumentParserService (pdfplumber)
        raw_text = ""
        try:
            parsed_doc = await document_parser.parse_document(content, "pdf")
            raw_text = parsed_doc.get("raw_text", "")
        except Exception as e_pdf:
            logger.warning("Document parser error during portfolio parse", error=str(e_pdf))
            try:
                import io
                import pdfplumber
                with pdfplumber.open(io.BytesIO(content)) as pdf:
                    for page in pdf.pages:
                        t = page.extract_text()
                        if t:
                            raw_text += t + "\n"
            except Exception as e_plumber:
                logger.warning("PDFPlumber error during portfolio parse", error=str(e_plumber))

        # 2. Try Gemini AI Extraction First
        ai_data = {}
        if raw_text and len(raw_text.strip()) >= 50:
            try:
                ai_data = await ai_extract_portfolio_from_resume(raw_text)
            except Exception as e_ai:
                logger.warning("Gemini AI extraction failed", error=str(e_ai))

        if ai_data and ai_data.get("projects") and len(ai_data.get("projects", [])) > 0:
            return {
                "status": "success",
                "source": "ai_system",
                "data": ai_data
            }

        # 3. Fallback to Local Rule-Based / NLP Parser
        parsed_data = parse_resume_to_portfolio_data(content, file.filename)
        return {
            "status": "success",
            "source": "fallback_parser",
            "data": parsed_data
        }
    except Exception as exc:
        logger.error("Failed to parse resume for portfolio", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Resume parsing failed: {str(exc)}"
        )


# ─── 1.1 Candidate Profile Photo Upload (Cloudinary Cloud Storage) ────────────
@router.post("/upload-photo", summary="Upload candidate profile photo to Cloudinary")
async def upload_portfolio_photo(
    file: UploadFile = File(...),
    current_user=Depends(get_current_user),
    user_repo: UserRepository = Depends(get_user_repo),
    portfolio_repo: PortfolioRepository = Depends(get_portfolio_repo),
):
    """
    Accepts multipart image upload, streams bytes directly to Cloudinary,
    and stores the HTTPS secure_url in user_profiles and users collections.
    """
    ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/jpg"}
    MAX_SIZE = 5 * 1024 * 1024  # 5MB

    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid image format. Supported formats: JPG, PNG, WEBP."
        )

    file_bytes = await file.read()
    if len(file_bytes) > MAX_SIZE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image size exceeds 5MB limit."
        )

    user_id = _authenticated_user_id(current_user)
    target_id = user_id
    
    try:
        secure_url, public_id = await upload_profile_picture(
            file_bytes=file_bytes,
            user_id=target_id
        )
    except Exception as upload_err:
        logger.error("Cloudinary upload failed", user_id=target_id, error=str(upload_err))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Cloudinary upload failed: {str(upload_err)}"
        )

    # Synchronize with main user account and user_profiles via pure repository
    if user_id:
        user_updates = {
            "profile_picture": secure_url,
            "profile_picture_public_id": public_id,
            "avatar_url": secure_url,
        }
        await user_repo.update(user_id, user_updates)
        await portfolio_repo.upsert_profile(user_id, {"avatar_url": secure_url})

    return {
        "status": "success",
        "avatar_url": secure_url,
        "url": secure_url,
        "public_id": public_id
    }


# ─── 2. AI Content Enhancer ───────────────────────────────────────────────────
class EnhanceRequest(BaseModel):
    raw_text: str
    target_role: Optional[str] = "Software Engineer"
    tone: Optional[str] = "Professional & High Impact"


@router.post("/enhance-content", summary="Enhance project summary or bio using professional action verbs")
async def enhance_portfolio_content(req: EnhanceRequest):
    if not req.raw_text or not req.raw_text.strip():
        raise HTTPException(status_code=400, detail="Text content cannot be empty.")

    raw = req.raw_text.strip()
    
    # AI Enhancement via Groq LLaMA 3.3 70B
    prompt = (
        "You are an elite technical portfolio and resume writer.\n"
        f"Transform the following raw project description or candidate bio for a '{req.target_role}' role.\n"
        f"Tone: {req.tone}.\n\n"
        "Guidelines:\n"
        "1. Start with high-impact power action verbs (e.g., Architected, Engineered, Spearheaded, Implemented).\n"
        "2. Make it concise (2-3 punchy sentences or clear bullets).\n"
        "3. Highlight technical depth, scalability, and measurable outcomes without inventing fake metrics if none exist.\n"
        "4. Return ONLY the enhanced plain text without markdown fences, quotes, or conversational filler.\n\n"
        f"Original text:\n{raw}"
    )

    enhanced = None
    try:
        enhanced = await groq_key_pool.chat_completion(
            messages=[
                {"role": "system", "content": "You are a professional software engineering portfolio copywriter."},
                {"role": "user", "content": prompt},
            ],
            model="openai/gpt-oss-120b",
            temperature=0.4,
            max_tokens=250,
            timeout=15.0,
        )
    except Exception as err:
        logger.warning("Groq content enhancer fallback triggered", error=str(err))

    if not enhanced:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI enhancement is temporarily unavailable. Please retry.",
        )

    # Synthesize smart quantifiable metric highlights matching this project
    from services.portfolio_service import extract_smart_metrics
    smart_highlights = extract_smart_metrics(req.target_role or "Project", enhanced or raw)

    return {
        "status": "success",
        "original": raw,
        "enhanced": enhanced,
        "highlights": smart_highlights
    }


# ─── 2.5 Check Slug Availability ──────────────────────────────────────────────
@router.get("/check-slug", summary="Check portfolio slug/username availability")
async def check_slug_availability(
    slug: str = Query(..., description="The slug or username to check"),
    user_id: Optional[str] = Depends(get_optional_user),
    user_repo: UserRepository = Depends(get_user_repo),
    portfolio_repo: PortfolioRepository = Depends(get_portfolio_repo),
):
    clean_slug = slug.strip().lower().replace(" ", "-")
    clean_slug = re.sub(r'[^a-z0-9_-]', '', clean_slug)

    if not clean_slug or len(clean_slug) < 3:
        return {
            "status": "success",
            "available": False,
            "message": "Slug must be at least 3 characters."
        }

    # Reserved slugs
    reserved = ["admin", "api", "dashboard", "login", "signup", "settings", "me", "public", "portfolio", "support", "help", "careershala"]
    if clean_slug in reserved:
        return {
            "status": "success",
            "available": False,
            "message": "This handle is reserved. Please pick another."
        }

    # Query user_profiles
    existing_profile = await portfolio_repo.get_by_username(clean_slug)

    if existing_profile:
        profile_uid = str(existing_profile.get("user_id", ""))
        if user_id and (profile_uid == str(user_id) or str(existing_profile.get("id")) == str(user_id)):
            return {
                "status": "success",
                "available": True,
                "message": "This is your current handle."
            }
        return {
            "status": "success",
            "available": False,
            "message": "Handle is already claimed. Try another."
        }

    # Query users collection
    existing_user = await user_repo.get_by_portfolio_slug(clean_slug)

    if existing_user:
        user_uid = str(getattr(existing_user, "id", None) or (existing_user.get("id") or existing_user.get("id") if isinstance(existing_user, dict) else ""))
        if user_id and user_uid == str(user_id):
            return {
                "status": "success",
                "available": True,
                "message": "Matches your account username."
            }
        return {
            "status": "success",
            "available": False,
            "message": "Handle is already taken. Try another."
        }

    return {
        "status": "success",
        "available": True,
        "message": "Handle is available!"
    }


# ─── 3. Save / Update User Portfolio (Syncs with User Profile) ─────────────────
@router.post("/save", summary="Create or update user portfolio profile")
@router.post("/publish", summary="Publish user portfolio profile")
async def save_portfolio(
    profile: PortfolioProfileModel,
    current_user=Depends(require_plan("pro")),
    user_repo: UserRepository = Depends(get_user_repo),
    portfolio_repo: PortfolioRepository = Depends(get_portfolio_repo),
):
    clean_username = profile.username.strip().lower()
    clean_username = re.sub(r'[^a-z0-9_-]', '', clean_username)
    if not clean_username or len(clean_username) < 3:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Portfolio URL slug must be at least 3 alphanumeric characters."
        )

    uid = _authenticated_user_id(current_user)

    # Check if this slug is claimed by a DIFFERENT user
    existing_by_slug = await portfolio_repo.get_by_username(clean_username)
    if existing_by_slug:
        owner_uid = str(existing_by_slug.get("user_id", ""))
        if uid and owner_uid and owner_uid != uid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"The portfolio handle '{clean_username}' is already claimed by another developer."
            )

    profile_dict = profile.model_dump(by_alias=True, exclude_unset=True)
    profile_dict.pop("id", None)
    profile_dict.pop("id", None)
    profile_dict["username"] = clean_username
    if uid:
        profile_dict["user_id"] = uid
    profile_dict["is_published"] = True
    profile_dict["email"] = str(current_user.email)
    profile_dict["updated_at"] = datetime.now(timezone.utc)

    # Preserve and sanitize dynamic domain-agnostic skills dictionary
    profile_dict["skills"] = sanitize_portfolio_skills(profile.skills)

    # Upsert by user_id if available, otherwise by username via portfolio_repo
    await portfolio_repo.upsert_profile(uid or clean_username, profile_dict)

    # Sync portfolio link, photo, headline, and social links to main user account
    if uid:
        user_updates = {
            "portfolio_slug": clean_username,
            "portfolio_url": f"/portfolio/{clean_username}",
            "is_portfolio_published": True,
        }
        if profile.avatar_url:
            user_updates["profile_picture"] = profile.avatar_url
            user_updates["avatar_url"] = profile.avatar_url
        if profile.headline:
            user_updates["headline"] = profile.headline
        if profile.bio:
            user_updates["bio"] = profile.bio
        if profile.location:
            user_updates["location"] = profile.location
        if profile.social_links:
            if profile.social_links.get("github"):
                user_updates["github_url"] = profile.social_links["github"]
            if profile.social_links.get("linkedin"):
                user_updates["linkedin_url"] = profile.social_links["linkedin"]

        await user_repo.update(uid, user_updates)

    # Initialize analytics document via portfolio_repo
    await portfolio_repo.record_view(clean_username)

    return {
        "status": "success",
        "message": "Portfolio saved and linked successfully to user account",
        "username": clean_username,
        "public_url": f"/portfolio/{clean_username}"
    }


@router.post("/unpublish", summary="Make the current user's portfolio private")
async def unpublish_portfolio(
    current_user=Depends(get_current_user),
    user_repo: UserRepository = Depends(get_user_repo),
    portfolio_repo: PortfolioRepository = Depends(get_portfolio_repo),
):
    uid = _authenticated_user_id(current_user)
    updated = await portfolio_repo.upsert_profile(uid, {"is_published": False})
    await user_repo.update(uid, {"is_portfolio_published": False})
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Portfolio not found.")
    return {"status": "success", "message": "Portfolio unpublished."}


# ─── 4. Get Current User's Saved Portfolio ────────────────────────────────────
@router.get("/me", summary="Fetch current user's portfolio data (auto-synced with resume)")
async def get_my_portfolio(
    sync_from_resume: bool = False,
    user_id: Optional[str] = Depends(get_optional_user),
    portfolio_repo: PortfolioRepository = Depends(get_portfolio_repo),
):
    if not user_id:
        return {"status": "empty", "data": None}
    return await build_or_sync_user_portfolio(user_id, sync_from_resume, portfolio_repo)


# ─── 5. Public Portfolio View ─────────────────────────────────────────────────
@router.get("/public/{username}", summary="Public portfolio viewer data")
async def get_public_portfolio(username: str, portfolio_repo: PortfolioRepository = Depends(get_portfolio_repo), user_repo: UserRepository = Depends(get_user_repo)):
    clean_username = username.strip().lower()
    norm_query = re.sub(r'[\s\-_]', '', clean_username)
    
    # Only explicitly published profiles are public.
    doc = await portfolio_repo.get_by_username(clean_username, published_only=True)

    # Resolve a saved published profile through the user's indexed slug.
    if not doc:
        matched_user_doc = await user_repo.get_by_portfolio_slug(clean_username)
        if matched_user_doc:
            uid = str(matched_user_doc.id)
            doc = await portfolio_repo.get_by_user_id(uid)

    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Portfolio not found or is currently private."
        )

    doc["id"] = str(doc.get("id", ""))
    doc["email"] = "protected@careershal.internal"
    if not doc.get("show_resume_publicly"):
        doc["resume_file_url"] = ""
    if doc.get("skills"):
        doc["skills"] = sanitize_portfolio_skills(doc["skills"])
    return {"status": "success", "data": doc}


# ─── 6. Analytics Event Tracker ───────────────────────────────────────────────
@router.post(
    "/analytics/track/{username}/{event_type}",
    summary="Track page views and clicks",
    dependencies=[Depends(rate_limit(60, 60))],
)
async def track_portfolio_event(
    request: Request,
    username: str,
    event_type: str,
    portfolio_repo: PortfolioRepository = Depends(get_portfolio_repo),
):
    clean_username = username.strip().lower()
    field_map = {
        "view": "total_views",
        "download": "resume_downloads",
        "contact_click": "contact_clicks"
    }
    field_name = field_map.get(event_type)
    if not field_name:
        raise HTTPException(status_code=400, detail="Invalid event type")

    await portfolio_repo.increment_counter(clean_username, field_name)
    return {"status": "tracked", "event": event_type}


@router.get("/analytics/{username}", summary="Get portfolio metrics")
async def get_portfolio_analytics(username: str, portfolio_repo: PortfolioRepository = Depends(get_portfolio_repo)):
    clean_username = username.strip().lower()
    return await portfolio_repo.get_analytics(clean_username)
