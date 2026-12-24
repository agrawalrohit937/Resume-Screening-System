"""B2B & Magic-Link Live Interview Routes — employer scheduling, Excel export, scorecards & magic WS."""
from datetime import datetime, timezone
from typing import List, Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Response, WebSocket, status
from pydantic import BaseModel, Field

from api.deps import get_current_user
from api.routes.live_interview import handle_interview_ws
from repositories.job_repo import JobRepository
from schemas.user_schema import UserModel, UserRole
from services.b2b_interview_service import B2BInterviewService

logger = structlog.get_logger(__name__)
router = APIRouter()

SCHEDULE_AUTHORITY_ROLES = {
    UserRole.INTERVIEWER,
    UserRole.EXECUTIVE,
    UserRole.PLATFORM_ADMIN,
}


def get_b2b_svc() -> B2BInterviewService:
    return B2BInterviewService()


class ScheduleInterviewRequest(BaseModel):
    job_id: Optional[str] = None
    job_title: str = "Software Engineer"
    full_job_description: Optional[str] = Field(
        default="Core engineering and domain competence interview assessment.",
        description="Full Job Description text",
    )
    interview_mode: str = Field(default="mixed", pattern="^(technical|behavioral|situational|mixed)$")
    difficulty: str = Field(default="medium", pattern="^(easy|medium|hard)$")
    custom_questions: Optional[List[str]] = Field(default_factory=list)
    expiry_hours: int = Field(default=48, ge=1, le=168)
    candidate_email: Optional[str] = None
    candidate_name: Optional[str] = None
    application_id: Optional[str] = None
    num_questions: int = Field(default=8, ge=4, le=16)


class BulkCandidateItem(BaseModel):
    candidate_name: str
    candidate_email: str
    application_id: Optional[str] = None


class BulkScheduleInterviewRequest(BaseModel):
    job_id: Optional[str] = None
    job_title: str = "Software Engineer"
    full_job_description: Optional[str] = Field(
        default="Core engineering and domain competence interview assessment.",
        description="Full Job Description text",
    )
    interview_mode: str = Field(default="mixed", pattern="^(technical|behavioral|situational|mixed)$")
    difficulty: str = Field(default="medium", pattern="^(easy|medium|hard)$")
    custom_questions: Optional[List[str]] = Field(default_factory=list)
    expiry_hours: int = Field(default=48, ge=1, le=168)
    candidates: List[BulkCandidateItem]
    num_questions: int = Field(default=8, ge=4, le=16)


async def _resolve_employer_context(user: UserModel, job_id: Optional[str]):
    user_roles = getattr(user, "roles", [user.role])
    if not any(r in SCHEDULE_AUTHORITY_ROLES for r in user_roles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Live Interview scheduling is restricted to Interviewers, Hiring Managers, and Executives.",
        )

    employer_name = getattr(user, "full_name", None) or "Hiring Manager"
    company_name = getattr(user, "company_name", None)
    company_logo = getattr(user, "company_logo", None)
    if job_id:
        try:
            job_doc = await JobRepository().get_by_id(str(job_id))
            if job_doc:
                company_name = job_doc.get("company_name") or job_doc.get("company") or company_name
                company_logo = job_doc.get("company_logo") or company_logo
        except Exception as e:
            logger.warning("Could not fetch job info for live interview schedule", error=str(e))
    return employer_name, (company_name or "CareerShala Technologies"), company_logo


@router.post("/schedule", status_code=status.HTTP_201_CREATED)
async def schedule_live_interview(
    payload: ScheduleInterviewRequest,
    user: UserModel = Depends(get_current_user),
    svc: B2BInterviewService = Depends(get_b2b_svc),
):
    """Schedule a B2B Live AI Interview session and dispatch magic link invitation."""
    employer_name, company_name, company_logo = await _resolve_employer_context(user, payload.job_id)
    result = await svc.schedule_employer_session(
        employer_id=str(user.id),
        employer_name=employer_name,
        company_name=company_name,
        job_id=payload.job_id,
        job_title=payload.job_title,
        full_job_description=payload.full_job_description,
        interview_mode=payload.interview_mode,
        difficulty=payload.difficulty,
        custom_questions=payload.custom_questions,
        expiry_hours=payload.expiry_hours,
        candidate_email=payload.candidate_email,
        candidate_name=payload.candidate_name,
        application_id=payload.application_id,
        num_questions=payload.num_questions,
        company_logo=company_logo,
    )
    return {"success": True, **result}


@router.post("/schedule/bulk", status_code=status.HTTP_201_CREATED)
async def schedule_bulk_live_interviews(
    payload: BulkScheduleInterviewRequest,
    user: UserModel = Depends(get_current_user),
    svc: B2BInterviewService = Depends(get_b2b_svc),
):
    """Bulk schedule Live AI interview sessions for an entire pipeline cohort."""
    employer_name, company_name, company_logo = await _resolve_employer_context(user, payload.job_id)
    result = await svc.schedule_bulk_employer_sessions(
        employer_id=str(user.id),
        employer_name=employer_name,
        company_name=company_name,
        job_id=payload.job_id,
        job_title=payload.job_title,
        full_job_description=payload.full_job_description,
        interview_mode=payload.interview_mode,
        difficulty=payload.difficulty,
        custom_questions=payload.custom_questions,
        expiry_hours=payload.expiry_hours,
        candidates=[c.model_dump() for c in payload.candidates],
        num_questions=payload.num_questions,
        company_logo=company_logo,
    )
    return {"success": True, **result}


@router.get("/employer/sessions")
async def list_employer_live_sessions(
    job_id: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default="all"),
    limit: int = Query(default=150, ge=1, le=300),
    user: UserModel = Depends(get_current_user),
    svc: B2BInterviewService = Depends(get_b2b_svc),
):
    """List B2B Live AI Interview sessions for the employer dashboard."""
    sessions = await svc.list_employer_sessions(
        employer_id=str(user.id),
        job_id=job_id,
        status_filter=status_filter,
        limit=limit,
    )
    return {"success": True, "sessions": sessions, "total": len(sessions)}


@router.get("/employer/export-excel")
async def export_employer_evaluations_excel(
    job_id: Optional[str] = Query(default=None),
    user: UserModel = Depends(get_current_user),
    svc: B2BInterviewService = Depends(get_b2b_svc),
):
    """Export all candidate AI interview evaluations into an Excel spreadsheet (.xlsx)."""
    excel_bytes = await svc.generate_excel_export(job_id=job_id, employer_id=str(user.id))
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    filename = f"live_interview_evaluations_{timestamp}.xlsx"
    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.get("/employer/scorecard/{session_id}")
async def get_employer_scorecard(
    session_id: str,
    user: UserModel = Depends(get_current_user),
    svc: B2BInterviewService = Depends(get_b2b_svc),
):
    """Fetch full AI interview scorecard for recruiter/employer dashboard."""
    scorecard = await svc.get_employer_scorecard(session_id)
    if not scorecard:
        raise HTTPException(status_code=404, detail="Scorecard not found")
    return {"success": True, "scorecard": scorecard}


@router.get("/magic/{token}")
async def get_magic_session(token: str, svc: B2BInterviewService = Depends(get_b2b_svc)):
    """Fetch session context via magic token for candidate landing page."""
    session = await svc.get_session_by_magic_token(token)
    if not session:
        raise HTTPException(status_code=404, detail="Interview session not found or invalid magic token.")
    return {"success": True, "session": session}


@router.post("/magic/{token}/start")
async def start_magic_session(token: str, svc: B2BInterviewService = Depends(get_b2b_svc)):
    """Candidate initiates assessment from SystemCheck."""
    session = await svc.get_session_by_magic_token(token)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.get("is_expired"):
        raise HTTPException(status_code=410, detail="This interview invitation link has expired.")
    if not await svc.start_magic_session(token):
        raise HTTPException(status_code=400, detail="Could not start session")
    return {"success": True, "started_at": datetime.now(timezone.utc).isoformat()}


@router.websocket("/magic/ws/{token}")
async def magic_interview_ws(websocket: WebSocket, token: str):
    """Real-time WebSocket channel for employer-scheduled magic-link interviews."""
    svc = get_b2b_svc()
    session_doc = await svc.get_session_by_magic_token(token)
    if not session_doc:
        await websocket.close(code=4404, reason="Session not found")
        return
    if session_doc.get("is_expired"):
        await websocket.close(code=4410, reason="Session expired")
        return

    await handle_interview_ws(
        websocket,
        thread_id=str(session_doc.get("session_id") or token),
        session_doc=session_doc,
        is_magic=True,
        save_answer_fn=lambda doc: svc.save_magic_answer(token, doc),
        record_cheat_fn=lambda ev: svc.record_magic_cheating_event(token, ev),
        complete_fn=lambda overall: svc.complete_magic_session(token, overall),
        refresh_doc_fn=lambda: svc.get_session_by_magic_token(token),
    )
