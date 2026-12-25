"""Candidate Live Interview Routes — JD extraction, practice sessions, history & WebSocket channel."""
import io
from datetime import datetime, timezone
from typing import List, Optional

import structlog
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field

from api.deps import get_current_user, get_resume_repo
from repositories.resume_repo import ResumeRepository
from schemas.user_schema import UserModel
from services.evaluation_service import EvaluationService
from services.interview_graph import run_interview_turn
from services.live_interview_service import LiveInterviewService

logger = structlog.get_logger(__name__)
router = APIRouter()
_eval_svc = EvaluationService()


def get_svc() -> LiveInterviewService:
    return LiveInterviewService()


class CreateSessionRequest(BaseModel):
    job_title: str = "Software Engineer"
    difficulty: str = Field(default="medium", pattern="^(easy|medium|hard|mixed)$")
    interview_type: str = Field(default="mixed", pattern="^(technical|behavioral|situational|mixed)$")
    num_questions: int = Field(default=8, ge=4, le=16)
    resume_id: Optional[str] = None
    job_description: Optional[str] = None


class SubmitAnswerRequest(BaseModel):
    question_id: Optional[int] = None
    question_text: str = ""
    category: str = "technical"
    answer: str = ""
    answer_source: str = "spoken"
    time_taken_secs: int = 0
    reattempted: bool = False
    is_followup: bool = False
    voice_pauses: int = 0
    speech_rate_wpm: float = 0.0


class CompleteSessionRequest(BaseModel):
    total_time_secs: int = 0


def _bad_pdf(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


@router.post("/extract-jd")
async def extract_single_page_jd(
    file: UploadFile = File(...),
    user: UserModel = Depends(get_current_user),
):
    """Extract text from a single-page JD PDF. Rejects multi-page PDFs."""
    if not (file.filename or "").lower().endswith(".pdf"):
        raise _bad_pdf("Only PDF files are supported. Please upload a 1-page PDF or paste the JD / required skills.")

    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise _bad_pdf("PDF file is too large (max 5 MB). Please paste the JD / required skills instead.")

    try:
        from pypdf import PdfReader

        pages = PdfReader(io.BytesIO(content)).pages
        if not pages:
            raise _bad_pdf("Uploaded PDF has no pages. Please paste the JD / required skills.")
        if len(pages) > 1:
            raise _bad_pdf(f"This PDF has {len(pages)} pages. Only single-page JD PDFs are accepted — please upload a 1-page PDF or paste the required skills / JD below.")
        extracted = (pages[0].extract_text() or "").strip()
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Failed to parse JD PDF", error=str(exc))
        raise _bad_pdf("Could not read this PDF. Please paste the JD / required skills manually.")

    if len(extracted) < 15:
        raise _bad_pdf("No readable text found in this PDF (it may be scanned). Please paste the JD / required skills below.")

    return {"success": True, "jd_text": extracted[:3500], "pages": 1}


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: CreateSessionRequest,
    user: UserModel = Depends(get_current_user),
    svc: LiveInterviewService = Depends(get_svc),
    resume_repo: ResumeRepository = Depends(get_resume_repo),
):
    user_roles = {r.value if hasattr(r, "value") else str(r).lower() for r in (user.roles or [user.role])}
    is_admin = "platform_admin" in user_roles or "admin" in user_roles
    user_plan = (getattr(user, "plan", None) or "free").strip().lower()
    is_premium = is_admin or (user_plan == "premium" and bool(getattr(user, "subscription_active", False)))

    if (payload.difficulty in ("medium", "hard") or payload.num_questions > 4) and not is_premium:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Real Interview & Challenge modes (8 questions) are exclusive to the Premium plan. Please upgrade to Premium or select Warm-up (4 questions).",
        )

    resume_skills: Optional[List[str]] = None
    experience_years: Optional[float] = None
    experience_titles: Optional[List[str]] = None
    target_resume = None

    if payload.resume_id:
        try:
            target_resume = await resume_repo.get_by_id_and_user(payload.resume_id, str(user.id))
        except Exception:
            pass
    else:
        try:
            target_resume = await resume_repo.get_primary_by_user(str(user.id))
            if not target_resume:
                user_resumes = await resume_repo.get_by_user(str(user.id), limit=1)
                target_resume = user_resumes[0] if user_resumes else None
        except Exception:
            pass

    if target_resume and target_resume.parsed_data:
        try:
            skills = getattr(target_resume.parsed_data, "technical_skills", None)
            if skills:
                resume_skills = skills[:12]
            experience_years = getattr(target_resume.parsed_data, "total_experience_years", None)
            work_exp = getattr(target_resume.parsed_data, "work_experience", []) or []
            experience_titles = [getattr(e, "title", str(e)) for e in work_exp[:3] if e]
        except Exception:
            pass

    data = await svc.create_session(
        user_id=str(user.id),
        job_title=payload.job_title,
        difficulty=payload.difficulty,
        interview_type=payload.interview_type,
        num_questions=payload.num_questions,
        resume_skills=resume_skills,
        experience_years=experience_years,
        experience_titles=experience_titles,
        job_description=payload.job_description,
    )
    return {"success": True, **data}


@router.post("/sessions/{session_id}/start")
async def start_session(
    session_id: str,
    user: UserModel = Depends(get_current_user),
    svc: LiveInterviewService = Depends(get_svc),
):
    if not await svc.start_session(session_id, str(user.id)):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"success": True, "started_at": datetime.now(timezone.utc).isoformat()}


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    user: UserModel = Depends(get_current_user),
    svc: LiveInterviewService = Depends(get_svc),
):
    session = await svc.get_session(session_id, str(user.id))
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@router.get("/history")
async def get_history(
    limit: int = Query(default=20, ge=1, le=100),
    user: UserModel = Depends(get_current_user),
    svc: LiveInterviewService = Depends(get_svc),
):
    history = await svc.get_user_history(str(user.id), limit=limit)
    return {"sessions": history, "total": len(history)}


async def _evaluate_and_save_answer(
    *,
    thread_id: str,
    session_doc: dict,
    data: dict,
    is_magic: bool,
    save_answer_fn,
    on_chunk=None,
):
    """Run LangGraph turn evaluation and persist answer document."""
    turn_out = await run_interview_turn(
        session_id=thread_id,
        job_title=session_doc.get("job_title", "Software Engineer"),
        difficulty=session_doc.get("difficulty", "medium"),
        question_id=data.get("question_id"),
        question_text=data.get("question_text", ""),
        category=data.get("category", "technical"),
        answer=data.get("answer", ""),
        voice_pauses=int(data.get("voice_pauses", 0) or 0),
        speech_rate_wpm=float(data.get("speech_rate_wpm", 0.0) or 0.0),
        is_followup=bool(data.get("is_followup", False)),
        on_chunk=on_chunk,
    )
    ev = turn_out["evaluation"]
    followup_q = turn_out["follow_up_question"]
    answer_doc = {
        "question_id": data.get("question_id"),
        "question_text": data.get("question_text", ""),
        "category": data.get("category", "technical"),
        "user_answer": data.get("answer", ""),
        "answer_source": data.get("answer_source", "voice" if is_magic else "spoken"),
        "time_taken_secs": int(data.get("time_taken_secs", 0) or 0),
        "reattempted": bool(data.get("reattempted", False)),
        "is_followup": bool(data.get("is_followup", False)),
        "ai_score": ev.get("overall_score", 0),
        "relevance_score": ev.get("relevance_score", 0),
        "clarity_score": ev.get("clarity_score", 0),
        "confidence_score": ev.get("confidence_score", 0),
        "filler_word_count": ev.get("filler_word_count", 0),
        "ai_feedback": ev.get("feedback", ""),
        "improvement_tips": ev.get("improvement_tips", []),
        "keywords_found": ev.get("keywords_found", []),
        "keywords_missing": ev.get("keywords_missing", []),
        "grade": ev.get("grade", "N/A"),
        "ideal_answer_summary": ev.get("ideal_answer_summary", ""),
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }
    await save_answer_fn(answer_doc)
    return ev, followup_q


async def _finalize_session_summary(
    *,
    session_doc: dict,
    total_time_secs: int,
    refresh_doc_fn,
    complete_fn,
):
    """Compute aggregate scores, generate executive summary, and mark session completed."""
    fresh_doc = await refresh_doc_fn() or session_doc
    answers = fresh_doc.get("answers", [])
    scores = [a.get("ai_score", 0) for a in answers if a.get("ai_score") is not None]
    conf = [a.get("confidence_score", 0) for a in answers]
    clar = [a.get("clarity_score", 0) for a in answers]
    relev = [a.get("relevance_score", 0) for a in answers]
    avg_score = sum(scores) / len(scores) if scores else 0
    qa_pairs = [{"question": a["question_text"], "answer": a["user_answer"], "score": a.get("ai_score", 0)} for a in answers]

    summary = await _eval_svc.generate_session_summary(
        job_title=fresh_doc.get("job_title", ""),
        qa_pairs=qa_pairs,
        overall_score=avg_score,
        cheating_score=fresh_doc.get("cheating_score", 0),
    )
    overall_data = {
        "overall_score": round(avg_score, 1),
        "avg_confidence": round(sum(conf) / len(conf), 1) if conf else 0,
        "avg_clarity": round(sum(clar) / len(clar), 1) if clar else 0,
        "avg_relevance": round(sum(relev) / len(relev), 1) if relev else 0,
        "strengths": summary.get("top_strengths", []),
        "weaknesses": summary.get("critical_gaps", []),
        "summary": summary.get("executive_summary", ""),
        "session_summary": summary,
        "total_time_secs": int(total_time_secs or 0),
    }
    completed = await complete_fn(overall_data)
    return completed, summary


@router.post("/sessions/{session_id}/answer")
async def submit_answer_http(
    session_id: str,
    payload: SubmitAnswerRequest,
    user: UserModel = Depends(get_current_user),
    svc: LiveInterviewService = Depends(get_svc),
):
    """HTTP fallback for submitting & evaluating an answer when WebSocket is unavailable."""
    user_id = str(user.id)
    session_doc = await svc.get_session(session_id, user_id)
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")

    ev, followup_q = await _evaluate_and_save_answer(
        thread_id=session_id,
        session_doc=session_doc,
        data=payload.model_dump(),
        is_magic=False,
        save_answer_fn=lambda doc: svc.save_answer(session_id, user_id, doc),
    )
    return {
        "success": True,
        "question_id": payload.question_id,
        "evaluation": ev,
        "follow_up_question": followup_q,
    }


@router.post("/sessions/{session_id}/complete")
async def complete_session_http(
    session_id: str,
    payload: CompleteSessionRequest,
    user: UserModel = Depends(get_current_user),
    svc: LiveInterviewService = Depends(get_svc),
):
    """HTTP fallback for completing a live interview session."""
    user_id = str(user.id)
    session_doc = await svc.get_session(session_id, user_id)
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")

    completed, summary = await _finalize_session_summary(
        session_doc=session_doc,
        total_time_secs=payload.total_time_secs,
        refresh_doc_fn=lambda: svc.get_session(session_id, user_id),
        complete_fn=lambda overall: svc.complete_session(session_id, user_id, overall),
    )
    return {"success": True, "session": completed, "summary": summary}


async def handle_interview_ws(
    websocket: WebSocket,
    *,
    thread_id: str,
    session_doc: dict,
    is_magic: bool,
    save_answer_fn,
    record_cheat_fn,
    complete_fn,
    refresh_doc_fn,
):
    """Shared real-time WebSocket message loop for candidate & magic-link interviews."""
    await websocket.accept()
    await websocket.send_json({"type": "connected", **({"magic": True} if is_magic else {"session_id": thread_id})})

    try:
        while True:
            msg = await websocket.receive_json()
            msg_type = msg.get("type")
            req_id = msg.get("req_id")
            data = msg.get("payload") or {}

            if msg_type == "ping":
                await websocket.send_json({"type": "pong", "req_id": req_id, "ts": datetime.now(timezone.utc).isoformat()})

            elif msg_type == "submit_answer":
                try:
                    async def _send_chunk(chunk: str):
                        await websocket.send_json({"type": "question_chunk", "req_id": req_id, "chunk": chunk})

                    ev, followup_q = await _evaluate_and_save_answer(
                        thread_id=thread_id,
                        session_doc=session_doc,
                        data=data,
                        is_magic=is_magic,
                        save_answer_fn=save_answer_fn,
                        on_chunk=_send_chunk,
                    )
                    if is_magic:
                        await websocket.send_json({
                            "type": "answer_result",
                            "req_id": req_id,
                            "success": True,
                            "question_id": data.get("question_id"),
                            "follow_up_question": followup_q,
                            "message": "Answer recorded securely",
                        })
                    else:
                        await websocket.send_json({
                            "type": "answer_result",
                            "req_id": req_id,
                            "success": True,
                            "question_id": data.get("question_id"),
                            "evaluation": ev,
                            "follow_up_question": followup_q,
                        })
                except Exception as turn_err:
                    logger.exception("WebSocket submit_answer failed", thread_id=thread_id, error=str(turn_err))
                    await websocket.send_json({"type": "error", "req_id": req_id, "detail": str(turn_err)})

            elif msg_type == "cheat_event":
                event = {
                    "event_type": data.get("event_type", "unknown"),
                    "severity": data.get("severity", "medium"),
                    "details": data.get("details"),
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }
                result = await record_cheat_fn(event)
                await websocket.send_json({"type": "cheat_ack", "req_id": req_id, "success": True, **result})

            elif msg_type == "complete_session":
                try:
                    completed, summary = await _finalize_session_summary(
                        session_doc=session_doc,
                        total_time_secs=int(data.get("total_time_secs", 0) or 0),
                        refresh_doc_fn=refresh_doc_fn,
                        complete_fn=complete_fn,
                    )
                    if is_magic:
                        await websocket.send_json({
                            "type": "session_completed",
                            "req_id": req_id,
                            "success": True,
                            "blind_submitted": True,
                            "message": "Assessment securely submitted to the hiring team.",
                            "completed_at": datetime.now(timezone.utc).isoformat(),
                        })
                    else:
                        await websocket.send_json({
                            "type": "session_completed",
                            "req_id": req_id,
                            "success": True,
                            "session": completed,
                            "summary": summary,
                        })
                except Exception as comp_err:
                    logger.exception("WebSocket complete_session failed", thread_id=thread_id, error=str(comp_err))
                    await websocket.send_json({"type": "error", "req_id": req_id, "detail": str(comp_err)})

            else:
                await websocket.send_json({"type": "error", "req_id": req_id, "detail": f"Unknown message type: {msg_type}"})
    except WebSocketDisconnect:
        logger.info("Interview WebSocket disconnected", thread_id=thread_id, is_magic=is_magic)
    except Exception as exc:
        logger.warning("Interview WebSocket error", thread_id=thread_id, is_magic=is_magic, error=str(exc))


@router.websocket("/ws/{session_id}")
async def live_interview_ws(
    websocket: WebSocket,
    session_id: str,
    token: Optional[str] = Query(default=None),
):
    """Real-time WebSocket channel for candidate live interview sessions."""
    from core.security import decode_token, verify_token_type

    jwt_token = token or websocket.cookies.get("access_token")
    if not jwt_token:
        await websocket.close(code=4401, reason="Missing authentication token")
        return

    payload_jwt = decode_token(jwt_token)
    if not payload_jwt or not verify_token_type(payload_jwt, "access"):
        await websocket.close(code=4401, reason="Invalid or expired token")
        return

    user_id = str(payload_jwt.get("sub") or "")
    if not user_id:
        await websocket.close(code=4401, reason="Invalid token subject")
        return

    svc = get_svc()
    session_doc = await svc.get_session(session_id, user_id)
    if not session_doc:
        await websocket.close(code=4404, reason="Session not found")
        return

    await handle_interview_ws(
        websocket,
        thread_id=session_id,
        session_doc=session_doc,
        is_magic=False,
        save_answer_fn=lambda doc: svc.save_answer(session_id, user_id, doc),
        record_cheat_fn=lambda ev: svc.record_cheating_event(session_id, user_id, ev),
        complete_fn=lambda overall: svc.complete_session(session_id, user_id, overall),
        refresh_doc_fn=lambda: svc.get_session(session_id, user_id),
    )
