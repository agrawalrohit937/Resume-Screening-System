"""
AI Interview Routes — AI question generation, answer evaluation, cheating, gamification
Extends existing /interview routes WITHOUT breaking them
"""
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Any

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from api.deps import get_current_user, get_resume_repo, get_interview_service

from schemas.resume_schema import ResumeStatus
from schemas.user_schema import UserModel
from repositories.resume_repo import ResumeRepository
from services.ai_interview_service import AIInterviewService
from services.gamification_service import GamificationService

logger = structlog.get_logger(__name__)
router = APIRouter(tags=["AI Interview"])
ai_router = APIRouter(prefix="/ai", tags=["AI Interview"])

# ─── Singletons ───────────────────────────────────────────────────────────────
_ai_interview_svc = AIInterviewService()


def get_gamification_service() -> GamificationService:
    return GamificationService()


# ─── Request/Response Models ──────────────────────────────────────────────────
class QuickPracticeRequest(BaseModel):
    topic: str
    difficulty: str = "medium"
    num_questions: int = 5


class AIInterviewRequest(BaseModel):
    resume_id: str
    job_title: str = "Software Engineer"
    job_description: Optional[str] = None
    difficulty: str = Field(default="medium", pattern="^(easy|medium|hard)$")
    interview_type: str = Field(default="mixed", pattern="^(technical|behavioral|situational|mixed)$")
    num_questions: int = Field(default=10, ge=3, le=25)


class AnswerFeedbackRequest(BaseModel):
    question: str
    user_answer: str
    ideal_answer: Optional[str] = ""
    question_type: str = "technical"
    difficulty: str = "medium"
    time_taken_seconds: Optional[int] = None


class InterviewCompleteRequest(BaseModel):
    session_id: str
    interview_score: float = Field(ge=0.0, le=1.0)
    questions_answered: int


# ─── POST /interview/quick-practice ──────────────────────────────────────────
@router.post("/quick-practice")
@ai_router.post("/quick-practice")
async def generate_quick_practice(
    payload: QuickPracticeRequest,
    current_user: UserModel = Depends(get_current_user),
    interview_service: AIInterviewService = Depends(get_interview_service),
):
    """
    Generate instant AI-powered Multiple Choice Questions (MCQs)
    for quick concept practice. No resume required.
    """
    if not payload.topic or not payload.topic.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="Topic cannot be empty."
        )
        
    try:
        result = await interview_service.generate_quick_practice_mcqs(
            topic=payload.topic,
            difficulty=payload.difficulty,
            num_questions=payload.num_questions
        )
        return result
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, 
            detail=f"Failed to generate practice questions: {str(e)}"
        )


# ─── POST /interview/ai/generate ──────────────────────────────────────────────
@ai_router.post("/generate")
async def generate_ai_interview(
    payload: AIInterviewRequest,
    current_user: UserModel = Depends(get_current_user),
    resume_repo: ResumeRepository = Depends(get_resume_repo),
):
    """Generate LLM-powered interview questions with ideal answers."""
    resume = await resume_repo.get_by_id_and_user(payload.resume_id, str(current_user.id))
    if not resume:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found.")
    if resume.status != ResumeStatus.PARSED:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Resume must be parsed before generating an interview.",
        )

    result = await _ai_interview_svc.generate_ai_questions(
        resume=resume,
        job_title=payload.job_title,
        job_description=payload.job_description,
        difficulty=payload.difficulty,
        interview_type=payload.interview_type,
        num_questions=payload.num_questions,
    )
    session_id = str(uuid.uuid4())
    return {
        "session_id": session_id,
        "resume_id": payload.resume_id,
        **result,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


# ─── POST /interview/feedback ──────────────────────────────────────────────────
@ai_router.post("/feedback")
async def evaluate_answer(
    payload: AnswerFeedbackRequest,
    current_user: UserModel = Depends(get_current_user),
):
    """Evaluate a candidate's answer using LLM and return detailed feedback."""
    if len(payload.user_answer.strip()) < 5:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Answer is too short to evaluate meaningfully.",
        )

    feedback = await _ai_interview_svc.evaluate_answer(
        question=payload.question,
        user_answer=payload.user_answer,
        ideal_answer=payload.ideal_answer or "",
        question_type=payload.question_type,
        difficulty=payload.difficulty,
    )

    # Speed bonus check
    if payload.time_taken_seconds and payload.time_taken_seconds <= 30 and feedback["score"] >= 8:
        feedback["speed_bonus"] = True
        feedback["bonus_points"] = 15
    else:
        feedback["speed_bonus"] = False
        feedback["bonus_points"] = 0

    return feedback


# ─── POST /interview/complete ─────────────────────────────────────────────────
@ai_router.post("/complete")
async def complete_interview_session(
    payload: InterviewCompleteRequest,
    current_user: UserModel = Depends(get_current_user),
    gamification: GamificationService = Depends(get_gamification_service),
):
    """Mark interview as complete and award gamification rewards."""
    result = await gamification.process_interview_result(
        user_id=str(current_user.id),
        interview_score=payload.interview_score,
        questions_answered=payload.questions_answered,
    )
    return {
        "session_id": payload.session_id,
        "status": "completed",
        "gamification": result,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


# ─── GET /interview/gamification/profile ─────────────────────────────────────
@ai_router.get("/gamification/profile")
async def get_gamification_profile(
    current_user: UserModel = Depends(get_current_user),
    gamification: GamificationService = Depends(get_gamification_service),
):
    """Get user's points, badges, streak, and level."""
    return await gamification.get_profile(str(current_user.id))


@ai_router.post("/gamification/daily-visit")
async def claim_daily_visit_reward(
    current_user: UserModel = Depends(get_current_user),
    gamification: GamificationService = Depends(get_gamification_service),
):
    """Award the once-per-day visit bonus."""
    return await gamification.claim_daily_visit_reward(str(current_user.id))


# ─── GET /interview/gamification/leaderboard ─────────────────────────────────
@ai_router.get("/gamification/leaderboard")
async def get_leaderboard(
    limit: int = 100,
    current_user: UserModel = Depends(get_current_user),
    gamification: GamificationService = Depends(get_gamification_service),
):
    """Global leaderboard — top performers by total points."""
    board = await gamification.get_leaderboard(limit=min(limit, 200))

    my_rank = next((e["rank"] for e in board if e["user_id"] == str(current_user.id)), None)

    return {
        "leaderboard": board,
        "my_rank": my_rank,
        "total_participants": len(board),
    }


# ─── GET /interview/badges/catalog ───────────────────────────────────────────
@ai_router.get("/badges/catalog")
async def get_badge_catalog(current_user: UserModel = Depends(get_current_user)):
    """List all available badges with requirements."""
    from services.gamification_service import BADGES
    return {"badges": [{"id": k, **v} for k, v in BADGES.items()]}


# Mount AI sub-router under main interview router
router.include_router(ai_router)
