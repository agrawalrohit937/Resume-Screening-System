from config.db import get_pg_session_factory
from sqlalchemy import select
from models.tables import User, Resume
"""
Portfolio API Routes — Resume auto-parsing, AI enhancer, portfolio CRUD, analytics, and contact relay
"""

from datetime import datetime, timezone
from typing import Optional
import html
import re
import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, Request, Query, status
from pydantic import BaseModel
import structlog
from slowapi import Limiter
from slowapi.util import get_remote_address

from api.deps import security, get_current_user, require_plan, get_portfolio_repo, get_user_repo
from repositories.portfolio_repo import PortfolioRepository
from repositories.user_repo import UserRepository
from core.config import settings
from core.security import decode_token
from core.llm_client import groq_key_pool
from schemas.portfolio_schema import (
    ContactMessageSchema,
    PortfolioProfileModel,
)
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
from services.email_service import EmailService
from services.cloudinary_service import upload_profile_picture
from services.document_parser_service import document_parser

logger = structlog.get_logger(__name__)
limiter = Limiter(key_func=get_remote_address)

router = APIRouter(tags=["Portfolio Generator"])


def _authenticated_user_id(current_user) -> str:
    return str(getattr(current_user, "id", None) or current_user["_id"])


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
        
        # 1. Extract raw text with Azure Document Intelligence + guardrail fallback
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
        async def _call_groq_enhancer(key: Optional[str]) -> Optional[str]:
            headers = {
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json"
            }
            payload = {
                "model": "openai/gpt-oss-120b",
                "messages": [

                    {"role": "system", "content": "You are a professional software engineering portfolio copywriter."},
                    {"role": "user", "content": prompt}
                ],
                "temperature": 0.4,
                "max_tokens": 250
            }
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post("https://api.groq.com/openai/v1/chat/completions", json=payload, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    return data["choices"][0]["message"]["content"].strip()
                return None

        enhanced = await groq_key_pool.execute_async_with_fallback(_call_groq_enhancer)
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
        if user_id and (profile_uid == str(user_id) or str(existing_profile.get("_id")) == str(user_id)):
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
        user_uid = str(getattr(existing_user, "id", None) or (existing_user.get("_id") or existing_user.get("id") if isinstance(existing_user, dict) else ""))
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
    profile_dict.pop("_id", None)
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

    doc["_id"] = str(doc.get("_id", ""))
    doc["email"] = "protected@careershal.internal"
    if not doc.get("show_resume_publicly"):
        doc["resume_file_url"] = ""
    if doc.get("skills"):
        doc["skills"] = sanitize_portfolio_skills(doc["skills"])
    return {"status": "success", "data": doc}


# ─── 6. Analytics Event Tracker ───────────────────────────────────────────────
@router.post("/analytics/track/{username}/{event_type}", summary="Track page views and clicks")
@limiter.limit("60/minute")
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


# ─── 7. Dynamic Contact Form Email Forwarder ──────────────────────────────────
@router.post("/contact/{username}", summary="Securely forward recruiter message to candidate email")
async def send_contact_message(
    username: str,
    msg: ContactMessageSchema,
    bg_tasks: BackgroundTasks,
    portfolio_repo: PortfolioRepository = Depends(get_portfolio_repo),
):
    clean_username = username.strip().lower()
    profile = await portfolio_repo.get_by_username(clean_username, published_only=True)
    if not profile or "email" not in profile:
        raise HTTPException(status_code=404, detail="Candidate not found.")

    target_email = profile["email"]
    safe_candidate_name = html.escape(str(profile.get("full_name") or username))
    safe_sender_name = html.escape(msg.sender_name)
    safe_sender_email = html.escape(str(msg.sender_email), quote=True)
    safe_subject = html.escape(msg.subject)
    safe_message = html.escape(msg.message)
    safe_company = html.escape(msg.company) if msg.company else ""

    # Increment contact clicks / messages in analytics
    await portfolio_repo.increment_counter(clean_username, "contact_clicks")

    # Dispatch email in background task
    async def _send_mail():
        logger.info(
            "Dispatching contact message to candidate",
            to_email=target_email,
            from_name=msg.sender_name,
            from_email=msg.sender_email
        )
        try:
            # We can use the existing EmailService if available
            email_svc = EmailService()
            subject = f"💼 [Recruiter Inquiry] {msg.subject} — CareerShala Portfolio"
            candidate_name = safe_candidate_name
            frontend_base = settings.FRONTEND_URL.rstrip('/')

            body_html = f"""<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">
<html xmlns="http://www.w3.org/1999/xhtml" lang="en">
<head>
  <meta http-equiv="Content-Type" content="text/html; charset=UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Recruiter message for {candidate_name}</title>
</head>
<body style="margin: 0; padding: 0; background-color: #f8fafc; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif; -webkit-font-smoothing: antialiased;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color: #f8fafc; padding: 48px 16px;">
    <tr>
      <td align="center">
        <!--[if (gte mso 9)|(IE)]>
        <table role="presentation" width="520" align="center" cellpadding="0" cellspacing="0" border="0">
          <tr>
            <td>
        <![endif]-->
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width: 520px; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; overflow: hidden;">
          
          <!-- Brand Header -->
          <tr>
            <td style="padding: 36px 40px 24px 40px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td>
                    <a href="{frontend_base}" target="_blank" style="text-decoration: none; display: inline-flex; align-items: center;">
                      <img src="{frontend_base}/logo_t.png" alt="CareerShala" width="30" height="30" style="display: block; width: 30px; height: 30px; border: 0; vertical-align: middle;" />
                      <span style="font-size: 18px; font-weight: 700; color: #0f172a; letter-spacing: -0.02em; margin-left: 10px; vertical-align: middle;">
                        Career<span style="color: #2E9BDA;">Shala</span> Portfolios
                      </span>
                    </a>
                  </td>
                  <td align="right">
                    <span style="font-size: 12px; font-weight: 600; color: #0284c7; background-color: #f0f9ff; padding: 4px 10px; border-radius: 6px;">
                      Recruiter Inquiry
                    </span>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Divider -->
          <tr>
            <td style="padding: 0 40px;">
              <div style="border-top: 1px solid #f1f5f9;"></div>
            </td>
          </tr>

          <!-- Hero Message -->
          <tr>
            <td style="padding: 32px 40px 24px 40px;">
              <h1 style="margin: 0 0 12px 0; font-size: 20px; font-weight: 700; color: #0f172a; line-height: 1.3;">
                New Opportunity Message
              </h1>
              <p style="margin: 0; font-size: 14px; color: #475569; line-height: 1.6;">
                Hi <strong>{safe_candidate_name}</strong>, a recruiter or collaborator viewed your developer portfolio and sent you a message directly through CareerShala.
              </p>
            </td>
          </tr>

          <!-- Sender Details Card -->
          <tr>
            <td style="padding: 0 40px 24px 40px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 16px;">
                <tr>
                  <td style="padding-bottom: 8px; font-size: 13px; color: #64748b;">
                    <strong>From:</strong> {safe_sender_name} &lt;<a href="mailto:{safe_sender_email}" style="color: #0284c7; text-decoration: none;">{safe_sender_email}</a>&gt;
                  </td>
                </tr>
                {f'<tr><td style="padding-bottom: 8px; font-size: 13px; color: #64748b;"><strong>Company:</strong> {safe_company}</td></tr>' if safe_company else ''}
                {f'<tr><td style="padding-bottom: 8px; font-size: 13px; color: #64748b;"><strong>Subject:</strong> {safe_subject}</td></tr>' if safe_subject else ''}
              </table>
            </td>
          </tr>

          <!-- Message Content Box -->
          <tr>
            <td style="padding: 0 40px 32px 40px;">
              <div style="background-color: #ffffff; border-left: 3px solid #0284c7; padding: 16px 20px; margin: 0; font-size: 14px; color: #1e293b; line-height: 1.6; white-space: pre-wrap;">
                {safe_message}
              </div>
            </td>
          </tr>

          <!-- CTA Button -->
          <tr>
            <td style="padding: 0 40px 36px 40px;" align="center">
              <table role="presentation" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td align="center" style="background-color: #0f172a; border-radius: 8px;">
                    <a href="mailto:{safe_sender_email}?subject=Re:%20{safe_subject}" target="_blank" style="display: inline-block; padding: 12px 28px; font-size: 14px; font-weight: 600; color: #ffffff; text-decoration: none; border-radius: 8px;">
                      Reply directly to {safe_sender_name} &rarr;
                    </a>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Divider -->
          <tr>
            <td style="padding: 0 40px;">
              <div style="border-top: 1px solid #f1f5f9;"></div>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding: 24px 40px 32px 40px;">
              <p style="margin: 0; font-size: 12px; color: #94a3b8; line-height: 1.5;">
                Sent via CareerShala Developer Portfolios (careershala.tech/portfolio/{username})
              </p>
            </td>
          </tr>

        </table>
        <!--[if (gte mso 9)|(IE)]>
            </td>
          </tr>
        </table>
        <![endif]-->
      </td>
    </tr>
  </table>
</body>
</html>"""

            if hasattr(email_svc, 'send_email'):
                await email_svc.send_email(
                    to_email=target_email,
                    subject=subject,
                    html_content=body_html,
                    reply_to_email=msg.sender_email,
                    reply_to_name=msg.sender_name,
                )
        except Exception as e:
            logger.error("Failed to forward contact email", error=str(e))

    bg_tasks.add_task(_send_mail)

    return {
        "status": "success",
        "message": f"Your message has been securely sent to {profile.get('full_name', 'the candidate')}."
    }
