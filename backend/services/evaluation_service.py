"""
Answer Evaluation Service — Groq LLM powered evaluation.
Scores 0-100 per answer and generates structured feedback & session summaries.
"""
from typing import Any, Dict, List, Optional, Tuple

import structlog

from core.llm_client import groq_key_pool
from utils.json_utils import parse_llm_json

logger = structlog.get_logger(__name__)

GROQ_MODEL = "openai/gpt-oss-120b"

HESITATION_SOUNDS = {"um", "uh", "ah", "er"}
STRUCTURAL_FILLERS = {"basically", "literally", "actually", "i mean", "you know", "kind of", "sort of"}

_ANSWER_PROMPT = """You are an expert technical interviewer evaluating a job interview answer.

ROLE BEING INTERVIEWED FOR: {job_title}
QUESTION CATEGORY: {category}
DIFFICULTY: {difficulty}
QUESTION: {question}
CANDIDATE'S ANSWER: {answer}
IDEAL ANSWER CONTEXT: {ideal}
FILLER WORDS DETECTED: {fillers}

Evaluate strictly and return ONLY valid JSON — no markdown, no explanation, no code fences:
{{
  "relevance_score": <0-100, how well answer addresses the question>,
  "clarity_score": <0-100, how clearly structured and articulate>,
  "confidence_score": <0-100, based on language certainty and completeness>,
  "technical_score": <0-100, technical accuracy and depth>,
  "star_scores": {{
    "situation_task_score": <0-100, context setup clarity>,
    "action_score": <0-100, individual contributions using I vs We>,
    "result_score": <0-100, quantified outcomes and learnings>
  }},
  "overall_score": <0-100, weighted composite>,
  "grade": "<A+|A|B+|B|C+|C|D|F>",
  "feedback": "<2-3 sentences of honest, constructive coach-style feedback>",
  "strengths": ["<strength 1>", "<strength 2>"],
  "weaknesses": ["<weakness 1>", "<weakness 2>"],
  "improvement_tips": ["<tip 1>", "<tip 2>", "<tip 3>"],
  "ideal_answer_summary": "<brief model answer in 2-3 sentences>",
  "keywords_found": ["<relevant term found in answer>"],
  "keywords_missing": ["<important term missing from answer>"],
  "confidence_indicators": {{
    "uses_hedge_language": <true|false>,
    "answer_is_complete": <true|false>,
    "shows_examples": <true|false>,
    "uses_structured_format": <true|false>
  }}
}}"""

_SUMMARY_PROMPT = """You are a career coach reviewing a mock interview for: {job_title}

OVERALL SCORE: {overall_score}/100
CHEATING SCORE: {cheating_pct:.0f}/100 (higher = more suspicious)

QUESTIONS AND ANSWERS:
{qa_text}

Write a comprehensive interview report. Return ONLY valid JSON:
{{
  "executive_summary": "<3-4 sentence overall performance summary>",
  "top_strengths": ["<strength 1>", "<strength 2>", "<strength 3>"],
  "critical_gaps": ["<gap 1>", "<gap 2>", "<gap 3>"],
  "skill_radar": {{
    "technical_knowledge": <0-100>,
    "communication": <0-100>,
    "problem_solving": <0-100>,
    "confidence": <0-100>,
    "interview_readiness": <0-100>
  }},
  "hiring_recommendation": "<Strong Yes|Yes|Maybe|No>",
  "next_steps": ["<action 1>", "<action 2>", "<action 3>"],
  "estimated_experience_level": "<junior|mid|senior|lead>"
}}"""


def _analyze_speech(answer: str, voice_pauses: int, speech_rate: float) -> Tuple[int, int]:
    """Return (total_fillers, confidence_penalty) calibrated for ESL speech."""
    words = [w.strip(".,!?") for w in answer.lower().split()]
    hesitations = sum(1 for w in words if w in HESITATION_SOUNDS)
    structurals = sum(1 for w in words if w in STRUCTURAL_FILLERS)

    penalty = 0
    if voice_pauses > 6:
        penalty += 5
    if voice_pauses > 12:
        penalty += 10
    if speech_rate > 0 and (speech_rate < 65 or speech_rate > 190):
        penalty += 8
    if hesitations > 5:
        penalty += 8
    if structurals > 7:
        penalty += 4
    return hesitations + structurals, penalty


def _parse_json_dict(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    data = parse_llm_json(raw, default=None)
    return data if isinstance(data, dict) else None


class EvaluationService:
    """Evaluates individual interview answers and generates holistic session summaries."""

    async def evaluate_answer(
        self,
        question: str,
        answer: str,
        category: str = "General",
        difficulty: str = "real_interview",
        job_title: str = "Software Engineer",
        ideal_answer: str = "",
        voice_pauses: int = 0,
        speech_rate: float = 0.0,
    ) -> Dict[str, Any]:
        """Evaluate an answer via Groq LLM with ESL speech calibration and heuristic fallback."""
        if len(answer.strip()) < 5:
            return self._empty_answer_result()

        fillers, conf_penalty = _analyze_speech(answer, voice_pauses, speech_rate)
        prompt = _ANSWER_PROMPT.format(
            job_title=job_title,
            category=category,
            difficulty=difficulty,
            question=question,
            answer=answer,
            ideal=ideal_answer or "Not provided — use your expertise.",
            fillers=fillers,
        )

        result = _parse_json_dict(await self.call_groq(prompt))
        if not result:
            raise RuntimeError("Groq evaluation failed or returned invalid JSON")

        result["confidence_score"] = max(0, result.get("confidence_score", 60) - conf_penalty)
        result["filler_word_count"] = fillers
        result["voice_pauses"] = voice_pauses
        result["speech_rate_wpm"] = round(speech_rate, 1)
        result["overall_score"] = round(
            result.get("relevance_score", 60) * 0.35
            + result.get("clarity_score", 60) * 0.25
            + result.get("confidence_score", 60) * 0.20
            + result.get("technical_score", 60) * 0.20,
            1,
        )

        logger.info("Answer evaluated", score=result["overall_score"])
        return result

    async def generate_session_summary(
        self,
        job_title: str,
        qa_pairs: List[Dict[str, Any]],
        overall_score: float,
        cheating_score: float,
    ) -> Dict[str, Any]:
        """Generate a holistic summary for the final report after all answers."""
        qa_text = "\n".join(
            f"Q{i + 1}: {qa['question']}\nA: {qa['answer'][:200]}...\nScore: {qa.get('score', 0)}/100"
            for i, qa in enumerate(qa_pairs[:10])
        )
        prompt = _SUMMARY_PROMPT.format(
            job_title=job_title,
            overall_score=overall_score,
            cheating_pct=cheating_score * 100,
            qa_text=qa_text,
        )
        parsed = _parse_json_dict(await self.call_groq(prompt))
        if not parsed:
            raise RuntimeError("Groq session summary failed or returned invalid JSON")
        return parsed

    async def call_groq(self, prompt: str) -> Optional[str]:
        """Execute a Groq chat completion using shared key pool rotation."""
        try:
            return await groq_key_pool.chat_completion(
                messages=[{"role": "user", "content": prompt}],
                model=GROQ_MODEL,
                temperature=0.3,
                max_tokens=1000,
                timeout=25.0,
            )
        except Exception as e:
            logger.error("Groq API error after rotation", error=str(e))
            return None

    def _empty_answer_result(self) -> Dict[str, Any]:
        return {
            "relevance_score": 0,
            "clarity_score": 0,
            "confidence_score": 0,
            "technical_score": 0,
            "overall_score": 0,
            "grade": "F",
            "feedback": "No answer provided for this question.",
            "strengths": [],
            "weaknesses": ["No answer given"],
            "improvement_tips": ["Always attempt to answer — partial answers are scored higher than blank ones."],
            "ideal_answer_summary": "",
            "keywords_found": [],
            "keywords_missing": [],
            "filler_word_count": 0,
        }
