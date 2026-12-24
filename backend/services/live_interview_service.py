"""Candidate Live Interview Service — practice session lifecycle + shared AI/proctoring core."""
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from repositories.interview_session_repo import InterviewSessionRepository
from schemas.interview_schema import SessionStatus
from services.ai_interview_service import AIInterviewService
from services.interview_prompts import build_live_interview_prompt
from utils.json_utils import parse_llm_json

_ai_svc = AIInterviewService()

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def _complete_payload(overall_data: Dict, now: str) -> Dict[str, Any]:
    return {
        "status": SessionStatus.COMPLETED,
        "overall_score": overall_data.get("overall_score"),
        "avg_confidence": overall_data.get("avg_confidence"),
        "avg_clarity": overall_data.get("avg_clarity"),
        "avg_relevance": overall_data.get("avg_relevance"),
        "strength_areas": overall_data.get("strengths", []),
        "weakness_areas": overall_data.get("weaknesses", []),
        "improvement_summary": overall_data.get("summary"),
        "session_summary": overall_data.get("session_summary"),
        "completed_at": now,
        "updated_at": now,
    }


async def generate_ai_questions(
    job_title: str,
    difficulty: str,
    interview_type: str,
    num_questions: int = 8,
    resume_skills: Optional[List[str]] = None,
    experience_years: Optional[float] = None,
    experience_titles: Optional[List[str]] = None,
    full_job_description: Optional[str] = None,
    custom_questions: Optional[List[str]] = None,
    candidate_summary: Optional[str] = None,
    candidate_projects: Optional[List[str]] = None,
) -> List[Dict]:
    """Generate structured interview questions via LLM (strict, raises on failure)."""
    custom_qs = [q.strip() for q in (custom_questions or []) if q and q.strip()]
    prompt = build_live_interview_prompt(
        job_title=job_title,
        difficulty=difficulty,
        interview_type=interview_type,
        num_questions=num_questions,
        skills=resume_skills or [],
        exp_years=experience_years or 0,
        experience_titles=experience_titles or [],
        full_job_description=full_job_description,
        custom_questions=custom_qs,
        candidate_summary=candidate_summary,
        candidate_projects=candidate_projects,
    )

    raw = await _ai_svc._call_llm(prompt, max_tokens=3500)
    if not raw:
        raise RuntimeError("AI question generation failed: LLM returned empty response")

    data = parse_llm_json(raw, default=None)
    if not isinstance(data, dict) or not data.get("questions"):
        raise RuntimeError("AI question generation failed: invalid questions JSON")

    ai_questions = [
        {
            "id": i + 1,
            "text": q.get("question", ""),
            "category": q.get("category", "General"),
            "difficulty": difficulty,
            "ideal_answer": q.get("ideal_answer", ""),
            "type": q.get("type", "technical"),
            "time_limit": q.get("time_limit_seconds", 120),
        }
        for i, q in enumerate(data["questions"][:num_questions])
    ]

    if custom_qs:
        existing = [q["text"].lower() for q in ai_questions]
        for cq in custom_qs:
            if not any(cq.lower() in et or et in cq.lower() for et in existing):
                ai_questions.insert(0, {
                    "id": 0,
                    "text": cq,
                    "category": "Employer Specific",
                    "difficulty": difficulty,
                    "ideal_answer": f"Clear, structured response addressing: {cq}",
                    "type": "custom",
                    "time_limit": 150,
                })
        ai_questions = ai_questions[: max(num_questions, len(custom_qs))]
        for idx, q in enumerate(ai_questions, 1):
            q["id"] = idx

    return ai_questions


async def record_cheating(session: Optional[Dict], event: Dict, updater) -> Dict:
    """Shared 3-warning proctoring strike & auto-abort handler."""
    if not session:
        return {"error": "Session not found"}
    warnings = len(session.get("cheating_events", [])) + 1
    score = round(min(1.0, warnings / 3), 2)
    aborted = warnings >= 3
    update: Dict[str, Any] = {
        "cheating_events": event,
        "cheating_score": score,
        "warning_count": warnings,
        "session_aborted": aborted,
        "updated_at": _now_iso(),
    }
    if aborted:
        update["status"] = SessionStatus.ABORTED
        update["abort_reason"] = "Exceeded maximum cheating warnings"
    await updater(update)
    return {
        "cheating_score": score,
        "warning_count": warnings,
        "session_aborted": aborted,
        "abort_reason": "Too many integrity violations" if aborted else None,
    }


class LiveInterviewService:
    """Manages candidate practice live interview sessions."""

    def __init__(self, repo: Optional[InterviewSessionRepository] = None):
        self.repo = repo or InterviewSessionRepository()

    async def create_session(
        self,
        user_id: str,
        job_title: str,
        difficulty: str,
        interview_type: str,
        num_questions: int = 8,
        resume_skills: Optional[List[str]] = None,
        experience_years: Optional[float] = None,
        experience_titles: Optional[List[str]] = None,
        job_description: Optional[str] = None,
    ) -> Dict:
        questions = await generate_ai_questions(
            job_title=job_title,
            difficulty=difficulty,
            interview_type=interview_type,
            num_questions=num_questions,
            resume_skills=resume_skills,
            experience_years=experience_years,
            experience_titles=experience_titles,
            full_job_description=job_description,
        )
        session_id = str(uuid.uuid4())
        now = _now_iso()
        await self.repo.create_session({
            "id": session_id,
            "user_id": user_id,
            "job_title": job_title,
            "difficulty": difficulty,
            "interview_type": interview_type,
            "status": SessionStatus.PENDING,
            "questions": questions,
            "answers": [],
            "cheating_events": [],
            "cheating_score": 0.0,
            "warning_count": 0,
            "session_aborted": False,
            "overall_score": None,
            "started_at": None,
            "completed_at": None,
            "created_at": now,
            "updated_at": now,
        })
        return {"session_id": session_id, "questions": questions, "total_questions": len(questions)}

    async def start_session(self, session_id: str, user_id: str) -> bool:
        now = _now_iso()
        return bool(await self.repo.update_by_id(session_id, {"status": SessionStatus.ACTIVE, "started_at": now, "updated_at": now}))

    async def save_answer(self, session_id: str, user_id: str, answer_data: Dict) -> bool:
        return bool(await self.repo.update_by_id(session_id, {"answers": answer_data, "updated_at": _now_iso()}))

    async def record_cheating_event(self, session_id: str, user_id: str, event: Dict) -> Dict:
        session = await self.repo.get_by_id(session_id, user_id=user_id)
        return await record_cheating(session, event, lambda u: self.repo.update_by_id(session_id, u))

    async def complete_session(self, session_id: str, user_id: str, overall_data: Dict) -> Dict:
        return await self.repo.update_by_id(session_id, _complete_payload(overall_data, _now_iso())) or {}

    async def get_session(self, session_id: str, user_id: str) -> Optional[Dict]:
        return await self.repo.get_by_id(session_id, user_id=user_id)

    async def get_user_history(self, user_id: str, limit: int = 20) -> List[Dict]:
        return await self.repo.list_sessions({"user_id": user_id}, limit=limit)
