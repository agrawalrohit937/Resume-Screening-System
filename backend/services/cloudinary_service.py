"""
Cloudinary Service — Centralized file upload/delete via Cloudinary.

Folder layout under the 'careerpilot' root:
    careerpilot/profile_pictures/
    careerpilot/resumes/
    careerpilot/ats_resumes/
    careerpilot/certificates/
    careerpilot/company_logos/
"""

import asyncio
import base64
import io
import os
import re
import time
import uuid
from functools import partial
from typing import Optional, Tuple

import cloudinary
import cloudinary.uploader
import cloudinary.utils
import structlog

from core.config import settings

logger = structlog.get_logger(__name__)

# ── Cloudinary folders ────────────────────────────────────────────────────────
FOLDER_ROOT = "careerpilot"
FOLDER_PROFILE_PICTURES = f"{FOLDER_ROOT}/profile_pictures"
FOLDER_RESUMES = f"{FOLDER_ROOT}/resumes"
FOLDER_ATS_RESUMES = f"{FOLDER_ROOT}/ats_resumes"
FOLDER_CERTIFICATES = f"{FOLDER_ROOT}/certificates"
FOLDER_COMPANY_LOGOS = f"{FOLDER_ROOT}/company_logos"

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif"}

cloudinary.config(
    cloud_name=settings.CLOUDINARY_CLOUD_NAME,
    api_key=settings.CLOUDINARY_API_KEY,
    api_secret=settings.CLOUDINARY_API_SECRET,
    secure=True,
)


# ── Core upload / delete ──────────────────────────────────────────────────────

def _sync_upload(
    file_bytes: bytes,
    folder: str,
    public_id: Optional[str] = None,
    resource_type: str = "auto",
    access_mode: Optional[str] = None,
    **extra_kwargs,
) -> dict:
    """Synchronous Cloudinary upload — called via run_in_executor to stay async-safe."""
    upload_kwargs: dict = {
        "folder": folder,
        "resource_type": resource_type,
        "overwrite": True,
        **extra_kwargs,
    }
    if public_id:
        upload_kwargs["public_id"] = public_id
    if access_mode:
        upload_kwargs["access_mode"] = access_mode

    with io.BytesIO(file_bytes) as bio:
        return cloudinary.uploader.upload(bio, **upload_kwargs)


async def upload_file(
    file_bytes: bytes,
    folder: str,
    public_id: Optional[str] = None,
    resource_type: str = "auto",
    access_mode: Optional[str] = None,
    **extra_kwargs,
) -> Tuple[str, str]:
    """Upload bytes to Cloudinary. Returns (secure_url, public_id)."""
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(
        None,
        partial(
            _sync_upload,
            file_bytes,
            folder,
            public_id,
            resource_type,
            access_mode,
            **extra_kwargs,
        ),
    )
    secure_url, pid = result["secure_url"], result["public_id"]
    logger.info("Cloudinary upload success", folder=folder, public_id=pid, url=secure_url)
    return secure_url, pid


async def delete_file(public_id: str, resource_type: str = "auto") -> dict:
    """Delete a Cloudinary asset by public_id. Silently ignores missing assets."""
    if not public_id:
        return {"result": "not found"}
    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None,
            partial(cloudinary.uploader.destroy, public_id, resource_type=resource_type),
        )
        if result.get("result") not in ("ok", "not found"):
            logger.warning("Cloudinary delete unexpected result", public_id=public_id, result=result)
        else:
            logger.info("Cloudinary delete success", public_id=public_id)
        return result
    except Exception as exc:
        logger.error("Cloudinary delete error", public_id=public_id, error=str(exc))
        return {"result": "error", "error": str(exc)}


# ── Convenience upload helpers per asset category ────────────────────────────

async def upload_profile_picture(file_bytes: bytes, user_id: str, ext: str = "jpg") -> Tuple[str, str]:
    """Upload user profile picture. Returns (secure_url, public_id)."""
    public_id = f"profile_{user_id}_{int(time.time())}"
    return await upload_file(file_bytes, FOLDER_PROFILE_PICTURES, public_id=public_id, resource_type="image")


async def upload_resume(file_bytes: bytes, filename: str) -> Tuple[str, str]:
    """Upload a PDF/DOCX resume with authenticated access mode. Returns (secure_url, public_id)."""
    _, ext = os.path.splitext(filename or "resume.pdf")
    unique_id = f"resume_{uuid.uuid4().hex[:8]}{ext or '.pdf'}"
    return await upload_file(
        file_bytes,
        FOLDER_RESUMES,
        public_id=unique_id,
        resource_type="raw",
        access_mode="authenticated",
    )


async def upload_ats_resume(file_bytes: bytes, filename: str) -> Tuple[str, str]:
    """Upload generated ATS resume PDF to Cloudinary with authenticated access."""
    safe_name = os.path.basename(filename or "ats_resume.pdf").strip()
    base = os.path.splitext(safe_name)[0].strip() or "ats_resume"
    public_id = "".join(c if (c.isalnum() or c in ("-", "_")) else "_" for c in base)
    return await upload_file(
        file_bytes,
        FOLDER_ATS_RESUMES,
        public_id=public_id,
        resource_type="raw",
        access_mode="authenticated",
        use_filename=True,
        unique_filename=False,
    )


async def upload_certificate(file_bytes: bytes, cert_id: str) -> Tuple[str, str]:
    """Upload certificate PDF to Cloudinary. Returns (secure_url, public_id)."""
    return await upload_file(
        file_bytes,
        FOLDER_CERTIFICATES,
        public_id=f"cert_{cert_id}",
        resource_type="raw",
        use_filename=True,
        unique_filename=False,
        filename=f"cert_{cert_id}.pdf",
    )


async def upload_base64_company_logo(b64_str: str, company_id: str = "company") -> Optional[str]:
    """Decodes a base64 data URI and uploads it to Cloudinary, returning the secure HTTPS URL."""
    if not b64_str or not isinstance(b64_str, str):
        return None
    b64_clean = b64_str.strip()
    if not b64_clean.startswith("data:image/"):
        return b64_clean
    try:
        _, data = b64_clean.split(",", 1)
        url, _ = await upload_file(base64.b64decode(data), FOLDER_COMPANY_LOGOS, resource_type="image")
        return url
    except Exception as e:
        logger.warning("Failed to upload base64 logo to Cloudinary", error=str(e))
        return None


# ── URL helpers ───────────────────────────────────────────────────────────────

def extract_public_id_from_url(url: str) -> Optional[str]:
    """Extracts canonical Cloudinary public_id from a raw or signed Cloudinary URL."""
    if not url:
        return None
    clean_url = str(url).split("#")[0]
    match = re.search(r"/(?:upload|authenticated)/(?:s--[^/]+--/)?(?:v\d+/)?(careerpilot/[^?#]+)", clean_url)
    return match.group(1) if match else None


def generate_signed_resume_url(
    public_id: str,
    expires_in: int = 3600,
    resource_type: str = "raw",
    delivery_type: str = "upload",
) -> str:
    """Generates a time-limited signed URL for resume delivery."""
    if not public_id:
        return ""

    clean_pid = str(public_id).strip()
    ver_match = re.search(r"/v(\d+)/", clean_pid)
    extracted = extract_public_id_from_url(clean_pid)
    if extracted:
        clean_pid = extracted
    if not clean_pid.startswith(FOLDER_ROOT) and not clean_pid.startswith("http"):
        clean_pid = f"{FOLDER_RESUMES}/{clean_pid}"

    url_kwargs: dict = {
        "resource_type": resource_type,
        "type": delivery_type,
        "sign_url": True,
        "expires_at": int(time.time()) + expires_in,
    }
    if ver_match:
        url_kwargs["version"] = ver_match.group(1)

    url, _ = cloudinary.utils.cloudinary_url(clean_pid, **url_kwargs)
    return url
