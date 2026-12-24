"""Prompt builder for 4-round structured live AI interview question generation."""
from typing import List, Optional

_TECH_KEYWORDS = (
    "software", "developer", "engineer", "sde", "backend", "frontend",
    "full stack", "fullstack", "python", "java", "react", "node",
    "data", "ml", "machine learning", "ai", "devops", "cloud",
    "architect", "programmer", "android", "ios", "qa", "sdet",
)

_TYPE_MAP = {
    "technical": "Focus primarily on technical depth, coding problem solving, tools, and system architecture.",
    "behavioral": "Use STAR-format behavioral questions evaluating leadership, ownership, and collaboration.",
    "situational": "Present practical scenarios, edge cases, and architectural trade-offs.",
    "mixed": "Comprehensive blend of hands-on technical validation, practical execution, and scenario problem-solving.",
}

_DIFF_MAP = {
    "easy": "Foundational concepts, straightforward direct questions, approachable scope.",
    "medium": "Mid-level practical depth, real-world engineering trade-offs and design.",
    "hard": "Senior-level deep dives, high-scale architectural bottlenecks, edge cases.",
}


def build_live_interview_prompt(
    job_title: str,
    difficulty: str,
    interview_type: str,
    num_questions: int,
    skills: List[str],
    exp_years: float,
    experience_titles: List[str],
    full_job_description: Optional[str] = None,
    custom_questions: Optional[List[str]] = None,
    candidate_summary: Optional[str] = None,
    candidate_projects: Optional[List[str]] = None,
) -> str:
    """Build the structured 4-round prompt for live interview question generation."""
    ctx_parts = []
    if skills:
        ctx_parts.append(f"- Verified Skills / Stack: {', '.join(skills[:15])}")
    if exp_years:
        ctx_parts.append(f"- Total Experience: {exp_years} years")
    if experience_titles:
        ctx_parts.append(f"- Past Verified Roles/Internships: {', '.join(experience_titles[:4])}")
    if candidate_projects:
        ctx_parts.append(f"- Candidate Key Projects: {'; '.join(candidate_projects[:4])}")
    if candidate_summary:
        ctx_parts.append(f"- Profile Summary: {candidate_summary[:300]}")

    has_resume = bool(ctx_parts)
    candidate_ctx = "\n".join(ctx_parts)
    jd_clean = (full_job_description or "").strip()
    jd_section = f"\n\nTARGET JOB DESCRIPTION (JD):\n{jd_clean[:3500]}\n" if jd_clean else ""

    formatted_cq = "\n".join(f"- {q}" for q in (custom_questions or []) if q.strip())
    custom_section = f"\n\nMANDATORY INTERVIEWER CUSTOM QUESTIONS:\n{formatted_cq}\n" if formatted_cq else ""

    role_and_jd = f"{job_title} {jd_clean} {' '.join(skills)}".lower()
    is_tech_role = any(kw in role_and_jd for kw in _TECH_KEYWORDS)

    n_dsa = 1 if num_questions >= 4 else 0
    remaining = max(1, num_questions - n_dsa)
    n_hypo = max(1, remaining // 3) if remaining >= 3 else 0
    rem_core = remaining - n_hypo
    n_resume = max(1, rem_core // 2)
    n_jd = max(1, rem_core - n_resume)

    if has_resume:
        r1 = (
            f"1. ROUND 1 — EXPERIENCE, RESUME & SKILLS ({n_resume} QUESTION(S)):\n"
            f"   - Probe strictly on verified skills, projects, and past roles in CANDIDATE RESUME PROFILE.\n"
            f"   - STRICT ANTI-HALLUCINATION RULE: ONLY mention companies/roles explicitly listed above.\n"
            f'   - Set "category" to "Resume & Experience" and "type" to "technical".'
        )
    else:
        r1 = (
            f"1. ROUND 1 — PRACTICAL EXPERIENCE & FOUNDATIONS ({n_resume} QUESTION(S)):\n"
            f"   - Candidate has not provided a resume. Ask practical, hands-on questions tailored to '{job_title}'.\n"
            f"   - STRICT ANTI-HALLUCINATION RULE: NEVER assume past internships or employers.\n"
            f'   - Set "category" to "Practical Experience" and "type" to "technical".'
        )

    if jd_clean:
        r2 = (
            f"2. ROUND 2 — JOB DESCRIPTION & CORE DOMAIN ({n_jd} QUESTION(S)):\n"
            f"   - Formulate questions directly from responsibilities, tech stack, and requirements in TARGET JOB DESCRIPTION.\n"
            f'   - Set "category" to "JD & Core Role" and "type" to "technical".'
        )
    else:
        r2 = (
            f"2. ROUND 2 — CORE ROLE COMPETENCIES ({n_jd} QUESTION(S)):\n"
            f"   - Formulate core domain questions for '{job_title}' at {_DIFF_MAP.get(difficulty, 'medium')} level.\n"
            f'   - Set "category" to "JD & Core Role" and "type" to "technical".'
        )

    r3 = (
        f"3. ROUND 3 — HYPOTHETICAL & REAL-WORLD SCENARIOS ({n_hypo} QUESTION(S)):\n"
        f"   - Present realistic workplace/production scenarios evaluating problem-solving, ownership, and trade-offs.\n"
        f'   - Set "category" to "Hypothetical Scenario" and "type" to "situational".'
    )

    if n_dsa == 0:
        r4 = ""
    elif is_tech_role:
        r4 = (
            f"4. ROUND 4 — DSA & ALGORITHMIC APPROACH ({n_dsa} QUESTION(S)):\n"
            f"   - Ask 1 verbal/conceptual DSA question (NO code editor). Ask for optimal approach, data structures, edge cases, and Big-O time/space complexity.\n"
            f'   - Set "category" to "DSA & Complexity" and "type" to "dsa".'
        )
    else:
        r4 = (
            f"4. ROUND 4 — PRACTICAL CASE STUDY ({n_dsa} QUESTION(S)):\n"
            f"   - Ask 1 realistic role-specific case study / execution plan question for '{job_title}'.\n"
            f'   - Set "category" to "Case Study" and "type" to "situational".'
        )

    return f"""You are an elite enterprise interviewer conducting a structured, realistic multi-round interview for the role: '{job_title}'.
{jd_section}
{f"CANDIDATE RESUME PROFILE:{chr(10)}{candidate_ctx}" if candidate_ctx else "CANDIDATE RESUME PROFILE: None provided (general role-based interview)."}
{custom_section}
INTERVIEW CONFIGURATION:
- Target Role: {job_title}
- Format: Structured Multi-Round Interview ({_TYPE_MAP.get(interview_type, _TYPE_MAP["mixed"])})
- Difficulty: {_DIFF_MAP.get(difficulty, _DIFF_MAP["medium"])}
- Total Questions Needed: {num_questions}

STRICT QUESTION LENGTH & CLARITY DIRECTIVES:
- Keep EVERY question short, crisp, and easy to understand (1 to 2 short sentences, max 15-25 words).
- Use simple, clear conversational English — avoid overly long, multi-part, or jargon-heavy paragraphs.
- NEVER invent placeholder company names like 'Company Y', 'Fintech startup', 'Startup X', 'ABC Corp'.
- Maintain the exact round progression order: Round 1 (Resume/Experience) -> Round 2 (JD/Core) -> Round 3 (Hypothetical) -> Round 4 (DSA/Case Study).

EXACT ROUND STRUCTURE:
{r1}

{r2}

{r3}

{r4}

5. MANDATORY CUSTOM QUESTIONS (IF ANY PROVIDED ABOVE):
   - Include any custom interviewer questions verbatim with "category": "Interviewer Custom Question" and "type": "custom".

Return ONLY valid JSON (no markdown fences, no explanatory text):
{{
  "questions": [
    {{
      "id": 1,
      "type": "technical|behavioral|situational|dsa|custom",
      "category": "Resume & Experience | Practical Experience | JD & Core Role | Hypothetical Scenario | DSA & Complexity | Case Study | Interviewer Custom Question",
      "question": "Full question text",
      "ideal_answer": "Model answer expectation including key concepts/complexity (2-3 sentences)",
      "time_limit_seconds": 150
    }}
  ]
}}"""
