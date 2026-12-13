"""Recruiter Service — business logic for applicant enrichment and hiring pipeline transitions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import structlog
from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import func, or_, select

from config.db import get_pg_session_factory
from models.tables import AuditLog, User
from repositories.application_repo import ApplicationRepository
from repositories.company_repo import CompanyRepository
from repositories.job_repo import JobRepository
from repositories.resume_repo import ResumeRepository
from repositories.user_repo import UserRepository
from schemas.application_schema import ApplicationStage
from schemas.user_schema import UserModel, UserRole

logger = structlog.get_logger(__name__)


async def _send_hire_notification(
    app_id: str,
    app_doc_snap: dict,
    current_user: UserModel,
    job_repo: JobRepository,
    company_repo: CompanyRepository,
) -> None:
    """Background task to send candidate hired email with company branding."""
    try:
        from services.email_service import EmailService

        user_repository = UserRepository()
        candidate_id = app_doc_snap.get("candidate_id")
        cand_doc = None
        if candidate_id:
            try:
                cand_doc = await user_repository.get_by_id(str(candidate_id))
            except Exception as exc:
                logger.warning("Could not look up candidate user by ID", candidate_id=candidate_id, error=str(exc))

        to_email = getattr(cand_doc, "email", None) or app_doc_snap.get("candidate_email")
        if not to_email:
            logger.warning("No email found for candidate in application, skipping hire email", application_id=app_id)
            return

        cand_name = getattr(cand_doc, "full_name", None) or app_doc_snap.get("candidate_name") or to_email.split("@")[0]
        job_title = "Position"
        company_name = "the hiring team"
        company_logo = None
        recruiter_email = None
        salary_range = None
        location = None

        try:
            j_doc = await job_repo.get_by_id(str(app_doc_snap.get("job_id", "")))
            if j_doc:
                job_title = j_doc.get("title") or job_title
                company_name = j_doc.get("company_name") or j_doc.get("company") or company_name
                company_logo = j_doc.get("company_logo")
                recruiter_email = j_doc.get("contact_email")
                salary_range = j_doc.get("salary_range")
                location = j_doc.get("location")
                if not recruiter_email and j_doc.get("created_by"):
                    rec_doc = await user_repository.get_by_id(str(j_doc["created_by"]))
                    if rec_doc:
                        recruiter_email = getattr(rec_doc, "email", None)

                job_tenant = j_doc.get("tenant_id")
                if job_tenant and job_tenant != "default":
                    c_doc = await company_repo.get_by_tenant_id(job_tenant)
                    if c_doc:
                        company_name = c_doc.get("company_name") or company_name
                        company_logo = c_doc.get("logo_url") or company_logo
        except Exception as exc:
            logger.warning("Could not resolve job details for hire email", error=str(exc))

        if not company_logo or company_name in ("the hiring team", "CareerShala Enterprise", "CareerShala Technologies"):
            c_user_tenant = getattr(current_user, "tenant_id", None)
            if c_user_tenant and c_user_tenant != "default":
                c_doc = await company_repo.get_by_tenant_id(c_user_tenant)
                if c_doc:
                    company_name = c_doc.get("company_name") or company_name
                    company_logo = c_doc.get("logo_url") or company_logo

        if not company_logo:
            company_logo = getattr(current_user, "company_logo", None)
        if not recruiter_email and getattr(current_user, "email", None):
            recruiter_email = current_user.email

        await EmailService().send_candidate_hired(
            to_email=to_email,
            candidate_name=cand_name,
            job_title=job_title,
            company_name=company_name,
            recruiter_email=recruiter_email,
            salary_range=salary_range,
            location=location,
            company_logo=company_logo,
        )
        logger.info("Candidate hired notification email sent successfully", to=to_email, job=job_title, company=company_name)
    except Exception as exc:
        logger.error("Hire email background task failed", application_id=app_id, error=str(exc))


async def change_application_stage(
    app_id: str,
    raw_stage: str,
    current_user: UserModel,
    app_repo: ApplicationRepository,
    job_repo: JobRepository,
    company_repo: CompanyRepository,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """Validate stage transition, enforce tenant ownership, persist stage + audit log, and schedule hire email."""
    app_doc = await job_repo.get_candidate_application_by_id(app_id)
    is_candidate_app = True
    if not app_doc:
        app_doc = await app_repo.get_by_id_only(app_id)
        is_candidate_app = False

    if not app_doc:
        raise HTTPException(status_code=404, detail="Application record not found.")

    valid_stages_map = {e.value.lower(): e.value for e in ApplicationStage}
    cleaned = raw_stage.strip()
    if cleaned.lower() not in valid_stages_map:
        valid_options = ", ".join(e.value for e in ApplicationStage)
        raise HTTPException(status_code=400, detail=f"Invalid stage '{cleaned}'. Must be one of: {valid_options}")
    target_stage = valid_stages_map[cleaned.lower()]
    now = datetime.now(timezone.utc)

    if not current_user.has_role(UserRole.PLATFORM_ADMIN):
        try:
            job_doc = await job_repo.get_by_id(str(app_doc.get("job_id", "")))
            if job_doc:
                job_tenant = job_doc.get("tenant_id", "default") or "default"
                user_tenant = getattr(current_user, "tenant_id", "default") or "default"
                created_by = job_doc.get("created_by")
                if str(created_by) != str(current_user.id) and job_tenant != user_tenant and user_tenant != "default" and job_tenant != "default":
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="You can only manage applications for your organization's job postings.",
                    )
        except HTTPException:
            raise
        except Exception:
            pass

    if is_candidate_app:
        await job_repo.update_candidate_application_stage(app_id, target_stage)
    else:
        await app_repo.update_stage(app_id, target_stage)

    logger.info("Application stage updated", application_id=app_id, new_stage=target_stage, updated_by=str(current_user.id))

    try:
        audit_event = {
            "event_type": "application_stage_changed",
            "sub_type": target_stage.lower(),
            "application_id": app_id,
            "job_id": str(app_doc.get("job_id", "")),
            "candidate_id": str(app_doc.get("candidate_id", "")),
            "tenant_id": str(getattr(current_user, "tenant_id", "default") or "default"),
            "actor_id": str(current_user.id),
            "previous_stage": str(app_doc.get("stage", "")),
            "new_stage": target_stage,
            "timestamp": now.isoformat(),
        }
        async with get_pg_session_factory()() as sess:
            sess.add(AuditLog(action=audit_event["event_type"], actor_id=audit_event["actor_id"], target_id=app_id, payload=audit_event))
            await sess.commit()
    except Exception as audit_err:
        logger.warning("Audit write failed (non-critical)", error=str(audit_err))

    if target_stage == "Hired":
        background_tasks.add_task(_send_hire_notification, app_id, app_doc, current_user, job_repo, company_repo)

    return {"success": True, "application_id": app_id, "stage": target_stage, "updated_at": now.isoformat()}


async def build_job_applications_response(
    job_id: str,
    job_doc: Dict[str, Any],
    stage: Optional[str],
    job_repo: JobRepository,
    resume_repo: ResumeRepository,
) -> Dict[str, Any]:
    """Fetch and enrich all applicants for a job with resume snapshots, avatars, and fallback scores."""
    app_docs = await job_repo.list_candidate_applications(job_id, stage=stage if stage and stage.lower() != "all" else None)
    missing_resume_ids = [str(app["resume_id"]) for app in app_docs if app.get("resume_id")]
    fallback_resumes_map = await resume_repo.get_multiple_by_ids(list(set(missing_resume_ids))) if missing_resume_ids else {}

    cand_ids = list({str(app["candidate_id"]) for app in app_docs if app.get("candidate_id")})
    cand_emails = list({str(app["candidate_email"]).lower().strip() for app in app_docs if app.get("candidate_email")})
    user_pictures_map: Dict[str, str] = {}
    if cand_ids or cand_emails:
        try:
            async with get_pg_session_factory()() as sess:
                filters = []
                if cand_ids:
                    filters.append(User.id.in_(cand_ids))
                if cand_emails:
                    filters.append(func.lower(User.email).in_(cand_emails))
                found_users = (await sess.execute(select(User).where(or_(*filters)))).scalars().all()
                for u in found_users:
                    pic = getattr(u, "profile_picture", None)
                    if pic:
                        user_pictures_map[str(u.id)] = pic
                        user_pictures_map[str(u.email).lower().strip()] = pic
        except Exception as exc:
            logger.warning("Failed to batch fetch candidate user pictures", error=str(exc))

    enriched_applications: List[Dict[str, Any]] = []
    for app in app_docs:
        resume_id = app.get("resume_id")
        resume_snapshot = app.get("resume_snapshot") or {}
        src = (
            resume_snapshot
            if (isinstance(resume_snapshot, dict) and (resume_snapshot.get("parsed_data") or resume_snapshot.get("file_url")))
            else (fallback_resumes_map.get(str(resume_id)) if resume_id else None) or {}
        )
        file_url = src.get("file_url")
        raw_parsed = src.get("parsed_data", {})
        parsed_data = raw_parsed.model_dump() if hasattr(raw_parsed, "model_dump") else (raw_parsed if isinstance(raw_parsed, dict) else {})

        contact = parsed_data.get("contact_info") or {}
        skills = parsed_data.get("skills") or parsed_data.get("technical_skills") or []
        summary = parsed_data.get("summary") or ""
        cand_name = app.get("candidate_name") or parsed_data.get("full_name") or contact.get("name") or "Applicant"
        cand_email = app.get("candidate_email") or contact.get("email") or ""

        cand_id_str = str(app.get("candidate_id", ""))
        cand_profile_pic = user_pictures_map.get(cand_id_str) or user_pictures_map.get(cand_email.lower().strip())

        raw_match_score = app.get("match_score")
        raw_recruiter_score = app.get("recruiter_score")
        if (raw_recruiter_score is None or raw_recruiter_score <= 0.0) and (skills or summary):
            job_reqs = {str(s).lower().strip() for s in (job_doc.get("required_skills") or [])}
            cand_s = {str(s).lower().strip() for s in skills}
            calc_val = round(max(35.0, min(95.0, (len(cand_s & job_reqs) / len(job_reqs)) * 100.0)), 1) if job_reqs else 65.0
            raw_match_score = raw_match_score if (raw_match_score and raw_match_score > 0) else calc_val
            raw_recruiter_score = raw_recruiter_score if (raw_recruiter_score and raw_recruiter_score > 0) else calc_val

        app_id_str = str(app["_id"])
        enriched_applications.append({
            "id": app_id_str,
            "_id": app_id_str,
            "job_id": job_id,
            "candidate_id": cand_id_str,
            "resume_id": str(resume_id) if resume_id else None,
            "resume_snapshot": resume_snapshot,
            "match_score": raw_match_score,
            "recruiter_score": raw_recruiter_score if raw_recruiter_score is not None else raw_match_score,
            "knockout_status": app.get("knockout_status") or {"passed": not bool(app.get("is_knockout", False)), "reasons": app.get("knockout_reasons") or []},
            "stage": app.get("stage", ApplicationStage.APPLIED.value),
            "candidate_name": cand_name,
            "candidate_email": cand_email,
            "notes": app.get("notes"),
            "details": app.get("details"),
            "created_at": app.get("created_at").isoformat() if hasattr(app.get("created_at"), "isoformat") else str(app.get("created_at", "")),
            "user": {"profile_picture": cand_profile_pic, "avatar_url": cand_profile_pic},
            "candidate": {
                "name": cand_name,
                "email": cand_email,
                "phone": contact.get("phone"),
                "location": contact.get("location") or "Remote",
                "linkedin": contact.get("linkedin"),
                "github": contact.get("github"),
                "portfolio": contact.get("portfolio"),
                "profile_picture": cand_profile_pic,
                "avatar_url": cand_profile_pic,
                "skills": skills,
                "experience_years": float(parsed_data.get("total_experience_years") or 0.0),
                "summary": summary,
                "work_experience": (parsed_data.get("work_experience") or [])[:4],
                "education": (parsed_data.get("education") or [])[:3],
                "file_url": file_url,
                "resume_download_url": f"/api/v1/jobs/resume/{resume_id}/download" if resume_id else None,
            },
        })

    job_info = {
        "id": str(job_doc["_id"]),
        "title": job_doc.get("title", "Untitled Role"),
        "company_name": job_doc.get("company_name", "Company"),
        "location": job_doc.get("location", "Remote"),
        "work_mode": job_doc.get("work_mode", "Remote"),
        "salary_range": job_doc.get("salary_range"),
        "status": job_doc.get("status", "open"),
        "department": job_doc.get("department"),
        "required_skills": job_doc.get("required_skills", []),
        "jd_text_raw": job_doc.get("jd_text_raw", ""),
        "min_years": job_doc.get("min_years", 0.0),
        "applicant_count": len(enriched_applications),
        "created_at": job_doc.get("created_at").isoformat() if hasattr(job_doc.get("created_at"), "isoformat") else str(job_doc.get("created_at", "")),
    }
    return {"job": job_info, "applications": enriched_applications, "applicants": enriched_applications, "total": len(enriched_applications)}
