"""B2B Live Interview Service — employer scheduling, magic-link lifecycle, scorecard sync & Excel export."""
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import structlog

from core.config import settings
from repositories.application_repo import ApplicationRepository
from repositories.interview_session_repo import InterviewSessionRepository
from repositories.resume_repo import ResumeRepository
from schemas.interview_schema import SessionStatus
from services.email_service import EmailService
from services.live_interview_service import (
    _complete_payload,
    _now_iso,
    generate_ai_questions,
    record_cheating,
)

logger = structlog.get_logger(__name__)

MODE_LABELS = {
    "technical": "Technical Core",
    "behavioral": "Behavioral Competency",
    "situational": "Situational Judgment",
    "mixed": "All-in-One Comprehensive Assessment",
}


def _is_expired(expires_at_val: Any) -> bool:
    if not expires_at_val:
        return False
    try:
        if isinstance(expires_at_val, datetime):
            exp_dt = expires_at_val if expires_at_val.tzinfo else expires_at_val.replace(tzinfo=timezone.utc)
        else:
            exp_dt = datetime.fromisoformat(str(expires_at_val).replace("Z", "+00:00"))
        return datetime.now(timezone.utc) > exp_dt
    except Exception:
        return False


class B2BInterviewService:
    def __init__(
        self,
        repo: Optional[InterviewSessionRepository] = None,
        app_repo: Optional[ApplicationRepository] = None,
        resume_repo: Optional[ResumeRepository] = None,
    ):
        self.repo = repo or InterviewSessionRepository()
        self.app_repo = app_repo or ApplicationRepository()
        self.resume_repo = resume_repo or ResumeRepository()

    # ── Candidate Resume Context & Invite Creation ────────────────────────────

    async def _extract_candidate_context(self, application_id: Optional[str]) -> Dict[str, Any]:
        ctx = {"skills": [], "exp_years": 0.0, "titles": [], "projects": [], "summary": ""}
        if not application_id:
            return ctx
        try:
            app_doc = await self.app_repo.find_by_id(str(application_id))
            if not app_doc:
                return ctx
            raw = (app_doc.get("resume_snapshot") or {}).get("parsed_data") or {}
            if not raw and app_doc.get("candidate_id"):
                res_doc = await self.resume_repo.find_by_user_id(str(app_doc["candidate_id"]))
                raw = (res_doc or {}).get("parsed_data") or {}
            if not raw:
                return ctx

            ctx["skills"] = list(raw.get("skills") or raw.get("technical_skills") or [])
            ctx["exp_years"] = float(raw.get("total_experience_years") or 0.0)
            ctx["summary"] = str(raw.get("summary") or "")
            for exp in raw.get("work_experience") or []:
                if isinstance(exp, dict):
                    t = exp.get("title") or exp.get("role") or ""
                    c = exp.get("company") or ""
                    if t:
                        ctx["titles"].append(f"{t} at {c}" if c else t)
            for prj in raw.get("projects") or []:
                if isinstance(prj, dict) and (prj.get("name") or prj.get("title")):
                    name = prj.get("name") or prj.get("title")
                    desc = prj.get("description") or ""
                    ctx["projects"].append(f"{name}: {desc[:120]}" if desc else name)
                elif isinstance(prj, str) and prj.strip():
                    ctx["projects"].append(prj.strip()[:120])
        except Exception as e:
            logger.debug("Failed to fetch candidate resume context", error=str(e))
        return ctx

    async def _create_b2b_invite(
        self,
        *,
        questions: List[Dict],
        employer_id: str,
        employer_name: str,
        company_name: str,
        job_id: Optional[str],
        job_title: str,
        full_job_description: str,
        interview_mode: str,
        difficulty: str,
        custom_qs: List[str],
        expiry_hours: int,
        candidate_email: Optional[str],
        candidate_name: Optional[str],
        application_id: Optional[str],
        company_logo: Optional[str],
    ) -> Dict[str, Any]:
        session_id = str(uuid.uuid4())
        magic_token = secrets.token_urlsafe(24)
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=expiry_hours)).isoformat()
        magic_link_url = f"{settings.FRONTEND_URL.rstrip('/')}/live-assessment/{magic_token}"
        now = _now_iso()

        await self.repo.create_session({
            "id": session_id,
            "user_id": None,
            "job_title": job_title,
            "difficulty": difficulty,
            "interview_type": interview_mode,
            "status": SessionStatus.PENDING,
            "questions": questions,
            "answers": [],
            "cheating_events": [],
            "cheating_score": 0.0,
            "warning_count": 0,
            "session_aborted": False,
            "overall_score": None,
            "is_employer_scheduled": True,
            "magic_token": magic_token,
            "expires_at": expires_at,
            "employer_id": employer_id,
            "employer_name": employer_name,
            "company_name": company_name,
            "job_id": job_id,
            "full_job_description": full_job_description,
            "custom_questions": custom_qs,
            "candidate_email": candidate_email,
            "candidate_name": candidate_name,
            "application_id": application_id,
            "magic_link_url": magic_link_url,
            "started_at": None,
            "completed_at": None,
            "created_at": now,
            "updated_at": now,
        })

        email_sent = False
        if candidate_email:
            try:
                email_sent = await EmailService().send_live_interview_invitation(
                    recipient_email=candidate_email,
                    candidate_name=candidate_name or "Candidate",
                    company_name=company_name,
                    job_title=job_title,
                    interview_mode_label=MODE_LABELS.get(interview_mode, "Live AI Assessment"),
                    magic_link_url=magic_link_url,
                    expiry_hours=expiry_hours,
                    company_logo=company_logo,
                )
            except Exception as err:
                logger.warning("Failed to dispatch magic link invitation email", error=str(err))

        return {
            "session_id": session_id,
            "candidate_name": candidate_name or "Candidate",
            "candidate_email": candidate_email,
            "magic_token": magic_token,
            "magic_link_url": magic_link_url,
            "expires_at": expires_at,
            "email_sent": email_sent,
        }

    # ── Employer Scheduling ───────────────────────────────────────────────────

    async def schedule_employer_session(
        self,
        employer_id: str,
        employer_name: str,
        company_name: str,
        job_id: Optional[str],
        job_title: str,
        full_job_description: str,
        interview_mode: str = "mixed",
        difficulty: str = "medium",
        custom_questions: Optional[List[str]] = None,
        expiry_hours: int = 48,
        candidate_email: Optional[str] = None,
        candidate_name: Optional[str] = None,
        application_id: Optional[str] = None,
        num_questions: int = 6,
        company_logo: Optional[str] = None,
    ) -> Dict:
        """Schedule a B2B live interview session and generate a candidate magic link."""
        custom_qs = [q.strip() for q in (custom_questions or []) if q and q.strip()]
        ctx = await self._extract_candidate_context(application_id)
        questions = await generate_ai_questions(
            job_title=job_title,
            difficulty=difficulty,
            interview_type=interview_mode,
            num_questions=max(num_questions or 10, 10),
            resume_skills=ctx["skills"],
            experience_years=ctx["exp_years"],
            experience_titles=ctx["titles"],
            full_job_description=full_job_description,
            custom_questions=custom_qs,
            candidate_summary=ctx["summary"],
            candidate_projects=ctx["projects"],
        )
        invite = await self._create_b2b_invite(
            questions=questions,
            employer_id=employer_id,
            employer_name=employer_name,
            company_name=company_name,
            job_id=job_id,
            job_title=job_title,
            full_job_description=full_job_description,
            interview_mode=interview_mode,
            difficulty=difficulty,
            custom_qs=custom_qs,
            expiry_hours=expiry_hours,
            candidate_email=candidate_email,
            candidate_name=candidate_name,
            application_id=application_id,
            company_logo=company_logo,
        )
        logger.info("B2B Employer Live Interview scheduled", session_id=invite["session_id"], company=company_name, job=job_title, token=invite["magic_token"])
        return {**invite, "total_questions": len(questions), "questions": questions}

    async def schedule_bulk_employer_sessions(
        self,
        employer_id: str,
        employer_name: str,
        company_name: str,
        job_id: Optional[str],
        job_title: str,
        full_job_description: str,
        interview_mode: str = "mixed",
        difficulty: str = "medium",
        custom_questions: Optional[List[str]] = None,
        expiry_hours: int = 48,
        candidates: List[Dict] = None,
        num_questions: int = 6,
        company_logo: Optional[str] = None,
    ) -> Dict:
        """Bulk schedule live AI interviews for multiple candidates."""
        custom_qs = [q.strip() for q in (custom_questions or []) if q and q.strip()]
        questions = await generate_ai_questions(
            job_title=job_title,
            difficulty=difficulty,
            interview_type=interview_mode,
            num_questions=num_questions,
            full_job_description=full_job_description,
            custom_questions=custom_qs,
        )

        created_sessions = [
            await self._create_b2b_invite(
                questions=questions,
                employer_id=employer_id,
                employer_name=employer_name,
                company_name=company_name,
                job_id=job_id,
                job_title=job_title,
                full_job_description=full_job_description,
                interview_mode=interview_mode,
                difficulty=difficulty,
                custom_qs=custom_qs,
                expiry_hours=expiry_hours,
                candidate_email=(cand.get("candidate_email") or "").strip(),
                candidate_name=(cand.get("candidate_name") or "").strip() or "Candidate",
                application_id=cand.get("application_id"),
                company_logo=company_logo,
            )
            for cand in (candidates or [])
        ]

        logger.info("Bulk scheduled Live AI Interviews", count=len(created_sessions), company=company_name, job=job_title)
        return {"scheduled_count": len(created_sessions), "sessions": created_sessions, "total_questions": len(questions)}

    # ── Magic Token Lifecycle ─────────────────────────────────────────────────

    async def get_session_by_magic_token(self, magic_token: str) -> Optional[Dict]:
        doc = await self.repo.get_by_magic_token(magic_token)
        if not doc:
            return None
        exp_val = doc.get("expires_at")
        return {
            "id": str(doc["id"]),
            "job_title": doc.get("job_title", ""),
            "company_name": doc.get("company_name", "Hiring Organization"),
            "difficulty": doc.get("difficulty", "medium"),
            "interview_type": doc.get("interview_type", "mixed"),
            "status": doc.get("status", SessionStatus.PENDING),
            "is_employer_scheduled": True,
            "is_expired": _is_expired(exp_val),
            "expires_at": exp_val.isoformat() if isinstance(exp_val, datetime) else str(exp_val or ""),
            "candidate_name": doc.get("candidate_name", ""),
            "candidate_email": doc.get("candidate_email", ""),
            "total_questions": len(doc.get("questions", [])),
            "questions": [
                {
                    "id": q.get("id"),
                    "text": q.get("text"),
                    "category": q.get("category", "General"),
                    "type": q.get("type", "technical"),
                    "time_limit": q.get("time_limit", 120),
                    "difficulty": q.get("difficulty", doc.get("difficulty", "medium")),
                }
                for q in doc.get("questions", [])
            ],
            "answers_count": len(doc.get("answers", [])),
            "session_aborted": doc.get("session_aborted", False),
            "abort_reason": doc.get("abort_reason"),
            "started_at": doc.get("started_at"),
            "completed_at": doc.get("completed_at"),
        }

    async def start_magic_session(self, magic_token: str) -> bool:
        now = _now_iso()
        return bool(await self.repo.update_by_token(magic_token, {"status": SessionStatus.ACTIVE, "started_at": now, "updated_at": now}))

    async def save_magic_answer(self, magic_token: str, answer_data: Dict) -> bool:
        return bool(await self.repo.update_by_token(magic_token, {"answers": answer_data, "updated_at": _now_iso()}))

    async def record_magic_cheating_event(self, magic_token: str, event: Dict) -> Dict:
        session = await self.repo.get_by_magic_token(magic_token)
        return await record_cheating(session, event, lambda u: self.repo.update_by_token(magic_token, u))

    async def complete_magic_session(self, magic_token: str, overall_data: Dict) -> Dict:
        now = _now_iso()
        await self.repo.update_by_token(magic_token, _complete_payload(overall_data, now))
        session = await self.repo.get_by_magic_token(magic_token)
        if not session:
            return {}

        session_id = str(session["id"])
        scorecard = {
            "session_id": session_id,
            "job_title": session.get("job_title"),
            "company_name": session.get("company_name"),
            "difficulty": session.get("difficulty"),
            "interview_type": session.get("interview_type"),
            "overall_score": overall_data.get("overall_score"),
            "avg_confidence": overall_data.get("avg_confidence"),
            "avg_clarity": overall_data.get("avg_clarity"),
            "avg_relevance": overall_data.get("avg_relevance"),
            "strengths": overall_data.get("strengths", []),
            "weaknesses": overall_data.get("weaknesses", []),
            "summary": overall_data.get("summary", ""),
            "session_summary": overall_data.get("session_summary", {}),
            "cheating_score": session.get("cheating_score", 0.0),
            "warning_count": session.get("warning_count", 0),
            "session_aborted": session.get("session_aborted", False),
            "total_questions": len(session.get("questions", [])),
            "answers": session.get("answers", []),
            "cheating_events": session.get("cheating_events", []),
            "completed_at": now,
        }
        try:
            if session.get("application_id"):
                await self.app_repo.update_fields(str(session["application_id"]), {
                    "live_interview_scorecard": scorecard,
                    "live_interview_completed": True,
                    "live_interview_score": overall_data.get("overall_score"),
                    "live_interview_session_id": session_id,
                })
                logger.info("Synchronized AI Live Interview scorecard to Recruiter Application", session_id=session_id)
        except Exception as err:
            logger.error("Failed to synchronize scorecard to applications table", error=str(err))

        session["id"] = session_id
        return session

    # ── Employer Reporting ────────────────────────────────────────────────────

    async def list_employer_sessions(
        self,
        employer_id: Optional[str] = None,
        job_id: Optional[str] = None,
        status_filter: Optional[str] = None,
        limit: int = 150,
    ) -> List[Dict]:
        query: Dict[str, Any] = {"is_employer_scheduled": True}
        if job_id:
            query["job_id"] = job_id
        if status_filter and status_filter != "all":
            query["status"] = status_filter

        docs = await self.repo.list_sessions(query, limit=limit)
        for d in docs:
            d["is_expired"] = _is_expired(d.get("expires_at"))
            d["answers_count"] = len(d.get("answers", []))
            d["total_questions"] = len(d.get("questions", []))
        return docs

    async def generate_excel_export(self, job_id: Optional[str] = None, employer_id: Optional[str] = None) -> bytes:
        from services.interview_export import build_sessions_excel

        sessions = await self.list_employer_sessions(employer_id=employer_id, job_id=job_id, limit=500)
        return build_sessions_excel(sessions, job_id=job_id)

    async def get_employer_scorecard(self, session_id: str) -> Optional[Dict]:
        return await self.repo.get_by_id(session_id)
