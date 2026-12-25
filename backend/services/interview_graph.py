"""
LangGraph-powered Live Interview Turn Orchestrator
Nodes: evaluate -> conditional route -> generate_probe (streams chunks)
Persists per-session follow-up budget & probed topics via MemorySaver checkpointer.
"""
from typing import Any, Awaitable, Callable, Dict, Optional, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from services.evaluation_service import EvaluationService

MAX_FOLLOWUPS_PER_INTERVIEW = 2

_PROBE_PROMPT = """You are a sharp, conversational human interviewer for '{job_title}'.
The candidate just answered this question:
QUESTION: {question_text}
CANDIDATE ANSWER: {answer}

WHAT WAS MISSING OR UNCLEAR:
- Missing concepts: {missing}
- Gaps: {weaknesses}

Write ONE short, natural follow-up question (max 12-18 words) in plain, everyday spoken English that probes ONLY what they missed or left unclear in their answer.
Avoid heavy or bookish words; sound like a friendly interviewer on a voice call.
NEVER repeat the original question. Return ONLY the follow-up question text, nothing else."""


class InterviewTurnState(TypedDict, total=False):
    job_title: str
    difficulty: str
    question_text: str
    category: str
    answer: str
    voice_pauses: int
    speech_rate_wpm: float
    is_followup: bool
    followup_count: int
    evaluation: Dict[str, Any]
    follow_up_question: Optional[str]


_eval_svc = EvaluationService()
_checkpointer = MemorySaver()


async def _evaluate_node(state: InterviewTurnState) -> Dict[str, Any]:
    """Score the candidate's answer and extract missing concepts."""
    eval_result = await _eval_svc.evaluate_answer(
        question=state.get("question_text", ""),
        answer=state.get("answer", ""),
        category=state.get("category", "General"),
        difficulty=state.get("difficulty", "real_interview"),
        job_title=state.get("job_title", "Software Engineer"),
        voice_pauses=state.get("voice_pauses", 0),
        speech_rate=state.get("speech_rate_wpm", 0.0),
    )
    return {"evaluation": eval_result, "follow_up_question": None}


def _route_after_eval(state: InterviewTurnState) -> str:
    """Decide whether to probe with a targeted follow-up or finish this turn."""
    if (
        state.get("is_followup")
        or state.get("followup_count", 0) >= MAX_FOLLOWUPS_PER_INTERVIEW
        or len((state.get("answer") or "").split()) < 10
    ):
        return END

    ev = state.get("evaluation") or {}
    if float(ev.get("overall_score", 100)) < 78 or ev.get("keywords_missing"):
        return "generate_probe"
    return END


async def _generate_probe_node(
    state: InterviewTurnState, config: RunnableConfig
) -> Dict[str, Any]:
    """Generate 1 short follow-up probe and stream it word-by-word to WebSocket."""
    ev = state.get("evaluation") or {}
    prompt = _PROBE_PROMPT.format(
        job_title=state.get("job_title", "Software Engineer"),
        question_text=state.get("question_text", ""),
        answer=state.get("answer", ""),
        missing=", ".join(ev.get("keywords_missing", [])[:4]) or "key details",
        weaknesses="; ".join(ev.get("weaknesses", [])[:2]) or "none",
    )

    probe_text = (await _eval_svc.call_groq(prompt) or "").strip().strip('"')
    if len(probe_text) < 8:
        return {"follow_up_question": None}

    on_chunk = config.get("configurable", {}).get("on_chunk")
    if on_chunk:
        for word in probe_text.split():
            await on_chunk(word + " ")

    return {
        "follow_up_question": probe_text,
        "followup_count": state.get("followup_count", 0) + 1,
    }


def _build_interview_graph():
    builder = StateGraph(InterviewTurnState)
    builder.add_node("evaluate", _evaluate_node)
    builder.add_node("generate_probe", _generate_probe_node)
    builder.set_entry_point("evaluate")
    builder.add_conditional_edges("evaluate", _route_after_eval, {"generate_probe": "generate_probe", END: END})
    builder.add_edge("generate_probe", END)
    return builder.compile(checkpointer=_checkpointer)


interview_turn_graph = _build_interview_graph()


async def run_interview_turn(
    *,
    session_id: str,
    job_title: str,
    difficulty: str,
    question_id: int,
    question_text: str,
    category: str,
    answer: str,
    voice_pauses: int = 0,
    speech_rate_wpm: float = 0.0,
    is_followup: bool = False,
    on_chunk: Optional[Callable[[str], Awaitable[None]]] = None,
) -> Dict[str, Any]:
    """Execute one LangGraph interview turn with per-session memory and optional chunk streaming."""
    result = await interview_turn_graph.ainvoke(
        {
            "job_title": job_title,
            "difficulty": difficulty,
            "question_text": question_text,
            "category": category,
            "answer": answer,
            "voice_pauses": voice_pauses,
            "speech_rate_wpm": speech_rate_wpm,
            "is_followup": is_followup,
        },
        config={"configurable": {"thread_id": session_id, "on_chunk": on_chunk}},
    )
    return {
        "evaluation": result.get("evaluation") or {},
        "follow_up_question": result.get("follow_up_question"),
    }
