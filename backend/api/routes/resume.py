from fastapi.responses import FileResponse, RedirectResponse
from config.db import get_pg_session_factory
from sqlalchemy import update
from models.tables import Resume, User
"""
Resume Routes — Upload, Parse, List, Delete
"""

import hashlib
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, Query, UploadFile, status

from services.tasks import task_manager, execute_resume_parse
from services.tasks.workers import execute_resume_upload_pipeline
from schemas.task_job_schema import JobType

from api.deps import (
    get_current_user, get_resume_repo, get_parser_service, get_user_repo
)
from core.config import settings
from schemas.resume_schema import (
    ResumeModel, ResumeStatus,
    ResumeUploadResponse, ResumeDetailResponse,
    ResumeListResponse, ResumeUpdateRequest,
)
from schemas.user_schema import UserModel, UserRole
from repositories.resume_repo import ResumeRepository
from repositories.user_repo import UserRepository
from services.parser_service import ParserService
from services.cloudinary_service import upload_resume, delete_file as cloudinary_delete, generate_signed_resume_url, extract_public_id_from_url
from utils.file_utils import validate_and_save_file, delete_file, sanitize_filename
from utils.validators import validate_document_id


logger = structlog.get_logger(__name__)


router = APIRouter()


async def _parse_resume_background(
    resume_id: str,
    file_path: str,
    file_type: str,
    resume_repo: ResumeRepository,
    user_repo: UserRepository,
    user_id: str,
    parser: ParserService,
):
    """Background task: parse uploaded resume and save structured data."""
    try:
        await resume_repo.update_status(resume_id, ResumeStatus.PROCESSING)
        parsed = await parser.parse_resume(file_path, file_type)
        parsed_dict = parsed.model_dump()
        await resume_repo.update_parsed_data(resume_id, parsed_dict)
        await user_repo.increment_counter(user_id, "total_resumes")
        logger.info("Resume parsed", resume_id=resume_id)

        # Trigger Copilot RAG chunk ingestion
        try:
            from services.copilot.rag.ingestion import ingest_resume_chunks
            resume_doc = await resume_repo.get_by_id(resume_id)
            tenant_id = resume_doc.get("tenant_id", "default") if resume_doc else "default"
            db_conn = getattr(resume_repo, "db", None) or getattr(resume_repo.collection, "database", None)
            await ingest_resume_chunks(
                db=db_conn,
                tenant_id=tenant_id,
                user_id=user_id,
                parsed_resume=parsed_dict,
                resume_id=resume_id,
            )
        except Exception as chunk_err:
            logger.warning("Copilot RAG chunk ingestion warning", error=str(chunk_err))

    except Exception as e:
        logger.exception("Resume parse background task failed", resume_id=resume_id, error=str(e))
        err_msg = f"Resume parse failed: {str(e)}"
        await resume_repo.update_status(resume_id, ResumeStatus.FAILED, error=err_msg)
        await resume_repo.update(resume_id, {"error_message": err_msg, "parse_error": err_msg})

    finally:
        if os.path.exists(file_path):
            os.remove(file_path)


async def _bg_upload_to_cloudinary(
    resume_bytes: bytes,
    filename: str,
    resume_id: str,
    user_id_str: str,
    original_filename: str,
):
    """Background task to upload resume to Cloudinary without delaying the upload response."""
    try:
        cloudinary_url, cloudinary_public_id = await upload_resume(resume_bytes, filename)
        if cloudinary_url:
            async with get_pg_session_factory()() as session:
                await session.execute(
                    update(Resume).where(Resume.id == str(resume_id)).values(
                        file_url=cloudinary_url,
                        cloudinary_public_id=cloudinary_public_id,
                        updated_at=datetime.now(timezone.utc),
                    )
                )
                await session.execute(
                    update(User).where(User.id == str(user_id_str)).values(
                        profile_resume_url=cloudinary_url,
                        profile_resume_name=original_filename,
                        updated_at=datetime.now(timezone.utc),
                    )
                )
                await session.commit()
            logger.info("Background Cloudinary upload finished", resume_id=resume_id, url=cloudinary_url)
    except Exception as e:
        logger.warning("Background Cloudinary upload warning", resume_id=resume_id, error=str(e))


@router.post("/upload", response_model=ResumeUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_resume_endpoint(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(..., description="PDF or DOCX resume file"),
    current_user: UserModel = Depends(get_current_user),
    resume_repo: ResumeRepository = Depends(get_resume_repo),
    user_repo: UserRepository = Depends(get_user_repo),
    parser: ParserService = Depends(get_parser_service),
):
    """Upload a resume (PDF/DOCX) — triggers async parsing."""

    # Save locally for parsing
    storage_path, filename, file_type, file_size = await validate_and_save_file(
        file, str(current_user.id)
    )

    # Read bytes for hash and async Cloudinary upload
    with open(storage_path, "rb") as f:
        resume_bytes = f.read()

    original_filename = sanitize_filename(file.filename or "resume")
    user_id_str = str(current_user.id)
    file_hash = hashlib.sha256(resume_bytes).hexdigest()

    # Fast-path local URL placeholder; Cloudinary populates this asynchronously
    file_url = f"/api/v1/resumes/download/{filename}"

    # Prepare document data
    resume_data = {
        "user_id": user_id_str,
        "filename": filename,
        "original_filename": original_filename,
        "file_type": file_type,
        "file_size_bytes": file_size,
        "storage_path": storage_path,       # for parsing (local temp path)
        "file_url": file_url,               # URL for recruiter view (enriched in bg)
        "cloudinary_public_id": None,
        "status": ResumeStatus.PENDING,
        "tags": [],
        "is_primary": True,
    }

    # Set previous resumes to non-primary and create new resume document
    resume_data.pop("id", None)
    resume = await resume_repo.create(resume_data)
    await resume_repo.set_primary_resume(user_id_str, str(resume.id))

    await user_repo.update(user_id_str, {
        "profile_resume_url": file_url,
        "profile_resume_name": original_filename,
    })

    # Non-blocking Cloudinary background upload
    background_tasks.add_task(
        _bg_upload_to_cloudinary,
        resume_bytes,
        filename,
        str(resume.id),
        user_id_str,
        original_filename,
    )

    # Compensating post-check: ensure user has exactly 1 primary resume
    await resume_repo.ensure_single_primary(user_id_str, str(resume.id))

    # Task 4.1: Compute idempotency key on (resume_id, file_hash)
    file_hash = hashlib.sha256(resume_bytes).hexdigest()
    idempotency_key = task_manager.compute_idempotency_key("parse", str(resume.id), file_hash)

    # Dispatched via TaskManager (Persistent Job Queue with live status tracking)
    tenant_id = getattr(current_user, "tenant_id", None) or "default"
    job_id = None
    try:
        job_record = await task_manager.enqueue_job(
            job_type=JobType.RESUME_PARSE_EMBED,
            payload={
                "resume_id": str(resume.id),
                "file_path": storage_path,
                "file_type": file_type,
                "user_id": str(current_user.id),
                "file_hash": file_hash,
                "tenant_id": tenant_id,
            },
            task_coro_func=execute_resume_upload_pipeline,
            tenant_id=tenant_id,
            user_id=str(current_user.id),
            idempotency_key=idempotency_key,
        )
        job_id = job_record.job_id if hasattr(job_record, "job_id") else getattr(job_record, "get", lambda k: None)("job_id")
    except Exception as q_err:
        logger.warning("Task manager enqueue failed, falling back to background_tasks", error=str(q_err))
        job_id = f"bg_{uuid.uuid4().hex[:12]}"
        background_tasks.add_task(
            _parse_resume_background,
            str(resume.id),
            storage_path,
            file_type,
            resume_repo,
            user_repo,
            str(current_user.id),
            parser,
        )

    return ResumeUploadResponse(
        resume_id=str(resume.id),
        filename=filename,
        status=ResumeStatus.PENDING,
        message="Resume uploaded. Parsing and embedding pipeline queued.",
        job_id=job_id,
    )


# ─── GET /resume/ ─────────────────────────────────────────────────────────────
@router.get("", response_model=ResumeListResponse)
@router.get("/", response_model=ResumeListResponse)
async def list_resumes(
    status_filter: ResumeStatus = Query(default=None, alias="status"),
    current_user: UserModel = Depends(get_current_user),
    resume_repo: ResumeRepository = Depends(get_resume_repo),
):
    """Return the authenticated user's latest primary resume."""
    resumes, _ = await resume_repo.get_by_user(
        str(current_user.id),
        skip=0,
        limit=1,
        status=status_filter,
    )
    return ResumeListResponse(
        resumes=[_resume_to_response(r) for r in resumes],
        total=len(resumes),
    )


# ─── GET /resume/{resume_id} ──────────────────────────────────────────────────
@router.get("/{resume_id}", response_model=ResumeDetailResponse)
async def get_resume(
    resume_id: str,
    current_user: UserModel = Depends(get_current_user),
    resume_repo: ResumeRepository = Depends(get_resume_repo),
):
    """Get a specific resume by ID."""
    validate_document_id(resume_id, "resume_id")
    resume = await resume_repo.get_by_id_and_user(resume_id, str(current_user.id))
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
    return _resume_to_response(resume)


# ─── PUT /resume/{resume_id} ──────────────────────────────────────────────────
@router.put("/{resume_id}", response_model=ResumeDetailResponse)
async def update_resume(
    resume_id: str,
    payload: ResumeUpdateRequest,
    current_user: UserModel = Depends(get_current_user),
    resume_repo: ResumeRepository = Depends(get_resume_repo),
):
    """Update resume tags or mark as primary."""
    validate_document_id(resume_id, "resume_id")
    resume = await resume_repo.get_by_id_and_user(resume_id, str(current_user.id))
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
    update_data = payload.model_dump(exclude_none=True)
    if update_data.get("is_primary") is True:
        await resume_repo.set_primary_resume(str(current_user.id), resume_id)
    updated = await resume_repo.update(resume_id, update_data)
    return _resume_to_response(updated)


# ─── POST /resume/{resume_id}/reparse ─────────────────────────────────────────
@router.post("/{resume_id}/reparse", response_model=ResumeUploadResponse)
async def reparse_resume(
    resume_id: str,
    background_tasks: BackgroundTasks,
    current_user: UserModel = Depends(get_current_user),
    resume_repo: ResumeRepository = Depends(get_resume_repo),
    user_repo: UserRepository = Depends(get_user_repo),
    parser: ParserService = Depends(get_parser_service),
):
    """Re-trigger parsing for an existing resume."""
    validate_document_id(resume_id, "resume_id")
    resume = await resume_repo.get_by_id_and_user(resume_id, str(current_user.id))
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")

    idempotency_key = task_manager.compute_idempotency_key("reparse", resume_id)
    await task_manager.enqueue_task(
        task_name="parse_resume",
        payload={
            "resume_id": resume_id,
            "file_path": resume.storage_path,
            "file_type": resume.file_type,
            "user_id": str(current_user.id),
            "resume_repo": resume_repo,
            "user_repo": user_repo,
            "parser": parser,
        },
        task_coro_func=execute_resume_parse,
        idempotency_key=idempotency_key,
    )
    return ResumeUploadResponse(
        resume_id=resume_id,
        filename=resume.filename,
        status=ResumeStatus.PENDING,
        message="Reparsing triggered.",
    )


# ─── DELETE /resume/{resume_id} ───────────────────────────────────────────────
@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resume(
    resume_id: str,
    current_user: UserModel = Depends(get_current_user),
    resume_repo: ResumeRepository = Depends(get_resume_repo),
):
    """Delete a resume — removes Cloudinary asset first, then database document."""
    validate_document_id(resume_id, "resume_id")
    resume = await resume_repo.get_by_id_and_user(resume_id, str(current_user.id))
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")

    # Delete from Cloudinary
    cloudinary_public_id = getattr(resume, "cloudinary_public_id", None)
    if cloudinary_public_id:
        await cloudinary_delete(cloudinary_public_id, resource_type="raw")

    # Also delete the local temp file if it still exists
    if resume.storage_path and os.path.exists(resume.storage_path):
        await delete_file(resume.storage_path)

    deleted = await resume_repo.delete(resume_id, str(current_user.id))
    if not deleted:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Delete failed.")



# ─── GET /download/{filename} ─────────────────────────────────────────────────
@router.get("/download/{filename}")
async def download_resume_by_filename(
    filename: str,
    current_user: UserModel = Depends(get_current_user),
    resume_repo: ResumeRepository = Depends(get_resume_repo),
):
    """Download/preview a resume file by its unique storage filename."""
    resume = await resume_repo.get_by_filename(filename)
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume file not found.")

    is_owner = str(getattr(resume, "user_id", "")) == str(current_user.id)
    is_staff = current_user.has_role(UserRole.RECRUITER, UserRole.INTERVIEWER, UserRole.EXECUTIVE)
    if not is_owner and not is_staff:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access this resume.")

    pid = getattr(resume, "cloudinary_public_id", None)
    if not pid and getattr(resume, "file_url", None) and "cloudinary.com" in resume.file_url:
        pid = extract_public_id_from_url(resume.file_url)
    if pid:
        signed = generate_signed_resume_url(pid, expires_in=3600)
        if signed:
            return RedirectResponse(url=signed)

    storage_path = getattr(resume, "storage_path", None)
    if storage_path and os.path.exists(storage_path):
        media_type = "application/pdf" if storage_path.endswith(".pdf") else "application/octet-stream"
        return FileResponse(
            storage_path,
            media_type=media_type,
            filename=getattr(resume, "original_filename", "resume.pdf"),
            headers={"Content-Disposition": f'inline; filename="{getattr(resume, "original_filename", "resume.pdf")}"'}
        )

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File is not available.")


# ─── GET /{resume_id}/preview ─────────────────────────────────────────────────
@router.get("/{resume_id}/preview")
async def preview_resume_by_id(
    resume_id: str,
    resume_repo: ResumeRepository = Depends(get_resume_repo),
):
    """Preview resume PDF directly by resume ID."""
    validate_document_id(resume_id, "resume_id")
    resume = await resume_repo.get_by_id(resume_id)
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")

    pid = getattr(resume, "cloudinary_public_id", None)
    if not pid and getattr(resume, "file_url", None) and "cloudinary.com" in resume.file_url:
        pid = extract_public_id_from_url(resume.file_url)
    if pid:
        signed = generate_signed_resume_url(pid, expires_in=3600)
        if signed:
            return RedirectResponse(url=signed)

    storage_path = getattr(resume, "storage_path", None)
    if storage_path and os.path.exists(storage_path):
        media_type = "application/pdf" if storage_path.endswith(".pdf") else "application/octet-stream"
        return FileResponse(
            storage_path,
            media_type=media_type,
            filename=getattr(resume, "original_filename", "resume.pdf"),
            headers={"Content-Disposition": f'inline; filename="{getattr(resume, "original_filename", "resume.pdf")}"'}
        )

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume preview not available.")

def _resume_to_response(resume: ResumeModel) -> ResumeDetailResponse:
    err = getattr(resume, "error_message", None) or getattr(resume, "parse_error", None)
    file_url = resume.file_url
    try:
        pid = getattr(resume, "cloudinary_public_id", None)
        if not pid and file_url and "cloudinary.com" in file_url:
            pid = extract_public_id_from_url(file_url)
        if pid:
            signed = generate_signed_resume_url(pid, expires_in=7200)
            if signed:
                file_url = signed
    except Exception:
        pass

    return ResumeDetailResponse(
        id=str(resume.id),
        user_id=resume.user_id,
        filename=resume.filename,
        original_filename=resume.original_filename,
        file_type=resume.file_type,
        file_url=file_url,
        file_size_bytes=resume.file_size_bytes,
        status=resume.status,
        parsed_data=resume.parsed_data,
        parse_error=err,
        error_message=err,
        tags=resume.tags,
        is_primary=resume.is_primary,
        version=resume.version,
        created_at=resume.created_at,
        updated_at=resume.updated_at,
    )


async def sweep_stuck_pending_resumes() -> Dict[str, Any]:
    """Mark resumes stuck in pending/processing for >10 minutes as failed."""
    now = datetime.now(timezone.utc)
    threshold = now - timedelta(minutes=10)
    session_factory = get_pg_session_factory()
    async with session_factory() as session:
        async with session.begin():
            stmt = (
                update(Resume)
                .where(
                    Resume.status.in_(["pending", "processing"]),
                    Resume.created_at < threshold,
                )
                .values(
                    status="failed",
                    error_message="Resume parsing timed out. Please retry parsing or re-upload your document.",
                    updated_at=now,
                )
            )
            res = await session.execute(stmt)
            swept_count = getattr(res, "rowcount", 0) or 0

    if swept_count > 0:
        logger.info("Completed stuck pending resume sweep via PostgreSQL", swept_count=swept_count)
    return {"swept": swept_count}


@router.post("/admin/sweep-stuck")
async def sweep_stuck_resumes_webhook(
    x_cron_secret: Optional[str] = Header(None, alias="X-Cron-Secret"),
):
    """
    Webhook endpoint to sweep stuck pending/processing resumes older than 10 minutes.
    Triggered periodically by external Azure Logic App or admin scheduler.
    """
    valid_cron_auth = (
        x_cron_secret
        and (
            (settings.CRON_SECRET and x_cron_secret == settings.CRON_SECRET)
            or (settings.SECRET_KEY and x_cron_secret == settings.SECRET_KEY)
        )
    )
    if not valid_cron_auth:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Cron-Secret header",
        )

    result = await sweep_stuck_pending_resumes()
    return {
        "status": "success",
        "message": "Sweep completed",
        "result": result,
    }
