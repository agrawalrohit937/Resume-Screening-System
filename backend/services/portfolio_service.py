"""
Portfolio Service — Robust resume parsing, intelligent 6-domain skill categorization,
and multi-project extraction engine for high-impact developer portfolios.
"""

import io
import re
import urllib.parse
from typing import Dict, List, Any, Optional
import structlog

logger = structlog.get_logger(__name__)

from services.skill_ontology import (
    CHILD_TO_PARENTS,
    normalize_skill,
)
from utils.nlp_utils import detect_skills_in_text

# ─── 6-Domain Mapping via Shared Skill Ontology ───────────────────────────────
CATEGORY_MAP: Dict[str, str] = {
    # AI & ML
    "Generative AI & LLMs": "machine_learning",
    "Machine Learning": "machine_learning",
    "Vector Databases": "machine_learning",
    "AI & Machine Learning": "machine_learning",
    # Data Science
    "Data Engineering": "data_science",
    "Data Science": "data_science",
    # Engineering
    "Backend Development": "backend",
    "Frontend Development": "frontend",
    "Relational Databases": "database",
    "NoSQL Databases": "database",
    "Databases": "database",
    # Tools & DevOps
    "Cloud Platforms": "tools",
    "Containerization & Orchestration": "tools",
    "DevOps & CI/CD": "tools",
    "DevOps & Infrastructure": "tools",
}


LEGACY_SKILL_KEY_MAP = {
    "machine_learning": "Machine Learning & AI",
    "data_science": "Data Science & Analytics",
    "backend": "Backend & Architecture",
    "frontend": "Frontend & UI Engineering",
    "database": "Databases & Storage",
    "tools": "Cloud & DevOps Architecture"
}

def sanitize_portfolio_skills(raw_skills: Any) -> Dict[str, List[str]]:
    """
    Guarantees that NO 'other', 'others', 'miscellaneous' category ever exists.
    Converts legacy snake_case keys into crisp titles and dynamically classifies
    any orphan or miscellaneous skills into proper engineering domain buckets.
    """
    if isinstance(raw_skills, dict):
        clean_dynamic = {}
        orphans = []
        for cat_name, skill_items in raw_skills.items():
            if not cat_name:
                continue
            cat_clean = cat_name.strip()
            
            # Map legacy snake_case names
            if cat_clean.lower() in LEGACY_SKILL_KEY_MAP:
                cat_clean = LEGACY_SKILL_KEY_MAP[cat_clean.lower()]
                
            items_list = []
            if isinstance(skill_items, list):
                for s in skill_items:
                    if s and str(s).strip():
                        canonical = normalize_skill(str(s).strip()) or str(s).strip()
                        if canonical not in items_list:
                            items_list.append(canonical)
            elif isinstance(skill_items, str) and skill_items.strip():
                items_list.append(skill_items.strip())

            # If this is an 'other' or generic category, collect as orphans to be reclassified
            if cat_clean.lower() in ["other", "others", "miscellaneous", "general", "basic skills", "uncategorized"]:
                orphans.extend(items_list)
            else:
                if items_list:
                    clean_dynamic[cat_clean] = items_list

        # If there were orphans in 'other', re-classify them into genuine domain categories
        if orphans:
            reclassified = categorize_skills(orphans)
            for r_cat, r_skills in reclassified.items():
                if r_cat in clean_dynamic:
                    for s in r_skills:
                        if s not in clean_dynamic[r_cat]:
                            clean_dynamic[r_cat].append(s)
                else:
                    clean_dynamic[r_cat] = r_skills

        # Strict Curation Cap: Limit every category to top 10 most impactful skills
        curated_dynamic = {
            cat: skills[:10] for cat, skills in clean_dynamic.items() if skills
        }

        if curated_dynamic:
            return curated_dynamic

    # If flat list, categorize directly
    return categorize_skills(raw_skills if isinstance(raw_skills, list) else [])


def categorize_skills(raw_skills: Any) -> Dict[str, List[str]]:
    """
    Intelligently categorizes skills into dynamic, domain-agnostic professional categories.
    If already a dictionary, sanitizes and returns dynamic keys with ZERO 'other' leftovers.
    If a flat list, dynamically clusters into articulate buckets with ZERO 'other' leftovers.
    """
    # 1. If dictionary, route through sanitize_portfolio_skills
    if isinstance(raw_skills, dict):
        clean_dict = {}
        orphans = []
        for cat_name, skill_items in raw_skills.items():
            if not cat_name:
                continue
            cat_clean = cat_name.strip()
            if cat_clean.lower() in LEGACY_SKILL_KEY_MAP:
                cat_clean = LEGACY_SKILL_KEY_MAP[cat_clean.lower()]

            items_list = []
            if isinstance(skill_items, list):
                for s in skill_items:
                    if s and str(s).strip():
                        canonical = normalize_skill(str(s).strip()) or str(s).strip()
                        if canonical not in items_list:
                            items_list.append(canonical)
            elif isinstance(skill_items, str) and skill_items.strip():
                items_list.append(skill_items.strip())

            if cat_clean.lower() in ["other", "others", "miscellaneous", "general", "basic skills", "uncategorized"]:
                orphans.extend(items_list)
            elif items_list:
                clean_dict[cat_clean] = items_list

        if orphans:
            reclassified = categorize_skills(orphans)
            for r_cat, r_skills in reclassified.items():
                if r_cat in clean_dict:
                    for s in r_skills:
                        if s not in clean_dict[r_cat]:
                            clean_dict[r_cat].append(s)
                else:
                    clean_dict[r_cat] = r_skills

        if clean_dict:
            return clean_dict

    # 2. If flat list or fallback, dynamically map into articulate professional buckets
    categorized: Dict[str, List[str]] = {
        "Machine Learning & AI": [],
        "Data Science & Analytics": [],
        "Backend & Architecture": [],
        "Frontend & UI Engineering": [],
        "Databases & Cloud Systems": []
    }
    
    seen = set()
    skills_list = raw_skills if isinstance(raw_skills, list) else []
    for skill in skills_list:
        if not skill:
            continue
        clean = str(skill).strip()
        canonical = normalize_skill(clean) or clean
        lower = canonical.lower()
        if lower in seen:
            continue
        seen.add(lower)
        
        # Check parents/categories in the centralized ontology knowledge graph
        parents = CHILD_TO_PARENTS.get(canonical, set())
        assigned_category = None
        
        for parent in parents:
            if parent in CATEGORY_MAP:
                mapped = CATEGORY_MAP[parent]
                if mapped == "machine_learning":
                    assigned_category = "Machine Learning & AI"
                elif mapped == "data_science":
                    assigned_category = "Data Science & Analytics"
                elif mapped == "backend":
                    assigned_category = "Backend & Architecture"
                elif mapped == "frontend":
                    assigned_category = "Frontend & UI Engineering"
                elif mapped in ["database", "tools"]:
                    assigned_category = "Databases & Cloud Systems"
                break
                
        if not assigned_category:
            # Language/Framework heuristics for edge-cases
            if any(ai in lower for ai in ["ai", "ml", "nlp", "llm", "deep learning", "neural", "pytorch", "tensorflow", "scikit"]):
                assigned_category = "Machine Learning & AI"
            elif any(ds in lower for ds in ["pandas", "numpy", "eda", "tableau", "power bi", "analytics", "statistics", "seaborn", "matplotlib"]):
                assigned_category = "Data Science & Analytics"
            elif lower in ["python", "java", "c++", "c#", "golang", "go", "php", "ruby", "rust", "fastapi", "django", "node", "express", "spring"]:
                assigned_category = "Backend & Architecture"
            elif lower in ["html", "css", "javascript", "typescript", "react", "vue", "angular", "tailwind", "next.js", "nextjs"]:
                assigned_category = "Frontend & UI Engineering"
            elif any(db in lower for db in ["sql", "mongo", "redis", "postgres", "mysql", "dynamo", "docker", "aws", "git", "linux", "gcp", "azure", "kubernetes"]):
                assigned_category = "Databases & Cloud Systems"
            else:
                assigned_category = "Backend & Architecture"
                
        categorized[assigned_category].append(canonical)
            
    # Filter out empty buckets
    return {k: v for k, v in categorized.items() if v}


def extract_smart_metrics(title: str, description: str, raw_highlights: List[str] = None) -> List[Dict[str, str]]:
    """
    Extracts only concise, verifiable metrics already present in the source text.
    Long bullet points are never converted into metric values.
    """
    metrics = []
    combined_text = f"{title} {description} {' '.join(raw_highlights or [])}"

    # 1. Look for genuine percentage numbers in text
    pct_match = re.search(r'(\b\d{1,3}(?:\.\d+)?%)\s*([a-zA-Z\s\-]{3,20})?', combined_text, re.I)
    if pct_match:
        val = pct_match.group(1).strip()
        lbl_raw = (pct_match.group(2) or "Accuracy").strip()
        lbl = re.sub(r'[^a-zA-Z\s]', '', lbl_raw).strip().title()
        if not lbl or len(lbl) > 20:
            lbl = "Accuracy / Metric"
        metrics.append({"value": val, "label": lbl})

    # 2. Look for ROC-AUC
    auc_match = re.search(r'(0\.\d{2,4})\s*(?:roc-auc|auc|score|f1)', combined_text, re.I)
    if auc_match and not any(m["label"] == "ROC-AUC" for m in metrics):
        metrics.append({"value": auc_match.group(1).strip(), "label": "ROC-AUC"})

    # 3. Look for Latency
    lat_match = re.search(r'(<\s*\d+(?:\.\d+)?\s*(?:ms|s|sec|seconds?))\b', combined_text, re.I)
    if lat_match:
        metrics.append({"value": lat_match.group(1).strip(), "label": "P99 Latency"})

    # 4. Look for Scale / Numbers (e.g. 10k+, 500+)
    scale_match = re.search(r'(\b\d+[\+kKmMbB]?\+?)\s*(?:users|qps|rps|queries|requests|downloads|records|items)', combined_text, re.I)
    if scale_match:
        metrics.append({"value": scale_match.group(1).strip(), "label": "Throughput / Scale"})

    return metrics[:3]


def clean_project_description(desc: str, title: str = "") -> str:
    """Cleans raw text into a clean 2-3 sentence project narrative without raw links or bullet garbage."""
    if not desc:
        return f"Architected and developed '{title}' featuring scalable end-to-end workflows and modern engineering principles."
    # Strip URLs
    cleaned = re.sub(r'https?://\S+', '', desc)
    # Strip bullet characters
    cleaned = re.sub(r'^[•\-\*\s]+', '', cleaned)
    cleaned = re.sub(r'\n[•\-\*\s]+', ' ', cleaned)
    cleaned = re.sub(r'(?:Live Demo|GitHub|Live|Demo|Repo|Stack|Technologies)\s*:\s*', '', cleaned, flags=re.I)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned).strip()
    if len(cleaned) > 350:
        cleaned = cleaned[:350].rsplit('.', 1)[0] + "."
    if not cleaned or len(cleaned) < 20:
        cleaned = f"Engineered and deployed a production-ready solution for {title} with end-to-end integration and high reliability."
    return cleaned


def extract_all_projects(raw_text: str, detected_skills: List[str]) -> List[Dict[str, Any]]:
    """
    Extracts ALL projects from resume text instead of just one.
    Splits by project headers, links, and double newlines.
    """
    projects: List[Dict[str, Any]] = []
    
    # 1. Locate the Projects section
    proj_section_match = re.search(
        r'(?i)(?:projects?|academic projects|key projects|notable projects|portfolio)[\s\:\n\r]+(.*?)(?=\n\s*(?:experience|employment|work history|education|certifications?|skills?|achievements?|publications?|\Z))',
        raw_text,
        re.DOTALL
    )
    
    section_text = proj_section_match.group(1).strip() if proj_section_match else raw_text
    
    # 2. Split into discrete project blocks
    raw_blocks = re.split(r'\n\s*\n+|(?<=\n)(?=[A-Z0-9][\w\s\-\:\(\)]+\s*(?:\||\–|\-|–|\(|202\d|201\d))', section_text)
    
    for block in raw_blocks:
        block = block.strip()
        if len(block) < 30:
            continue
            
        lines = [l.strip() for l in block.split('\n') if l.strip()]
        if not lines:
            continue
            
        # Find genuine title line (not a link, not a section header)
        title_line = ""
        for line in lines:
            if any(h in line.lower() for h in ['skills', 'education', 'certifications', 'experience', 'declaration', 'http://', 'https://', 'live demo', 'github:']):
                continue
            if len(line) > 3:
                title_line = line
                break

        if not title_line:
            continue

        # Extract Project Title
        title = re.sub(r'[\(\[\{].*?[\)\]\}]', '', title_line).strip()
        title = re.sub(r'\s*[\–\-\|]\s*(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|20\d\d).*$', '', title, flags=re.I).strip()
        if len(title) > 75:
            title = title[:75].strip()
        if not title or title.lower().startswith('http') or len(title) < 3:
            continue

        # Extract Year
        year_match = re.search(r'\b(202\d|201\d)\b', block)
        year = year_match.group(0) if year_match else "2026"

        # Extract Links
        github_match = re.search(r'https?://(?:www\.)?github\.com/[a-zA-Z0-9_\-\/]+', block)
        live_match = re.search(r'https?://[a-zA-Z0-9_\-\.]+\.(?:careershala\.tech|onrender\.com|vercel\.app|streamlit\.app|app|com|dev|io)[^\s\)\,\"]*', block)
        medium_match = re.search(r'https?://(?:medium\.com|towardsdatascience\.com)/[^\s\)]+', block)

        # Extract Description (Clean out links and header lines)
        desc_lines = []
        for l in lines:
            if l == title_line:
                continue
            if re.search(r'^(?:live demo|github|live|demo|repo|stack|technologies)\s*:', l, re.I):
                continue
            cleaned_line = re.sub(r'https?://\S+', '', l).strip()
            cleaned_line = re.sub(r'^(?:Live Demo|GitHub|Live|Demo|Repo)\s*:\s*', '', cleaned_line, flags=re.I).strip()
            if cleaned_line and len(cleaned_line) > 5:
                desc_lines.append(cleaned_line)

        raw_desc = " ".join(desc_lines)
        description = clean_project_description(raw_desc, title=title)

        # Extract Technologies used in this project using centralized skill detection
        tech_found, _ = detect_skills_in_text(block)
        proj_skills = [normalize_skill(s) or s.title() for s in tech_found]

        if proj_skills:
            cat_tag = " · ".join(proj_skills[:3]).upper()
        else:
            cat_tag = "AI & SOFTWARE"

        # Extract & synthesize smart quantifiable metrics
        highlights = extract_smart_metrics(title, raw_desc, desc_lines)

        # Smart automated placeholder cover
        sanitized_title = urllib.parse.quote(title[:30] if title else "Project Cover")
        placeholder_url = f"https://placehold.co/1200x800/1e293b/38bdf8?text={sanitized_title}"

        projects.append({
            "title": title,
            "category": cat_tag,
            "year": year,
            "description": description,
            "technologies": proj_skills[:8],
            "live_url": live_match.group(0) if live_match else "",
            "github_url": github_match.group(0) if github_match else "",
            "notes_url": medium_match.group(0) if medium_match else "",
            "highlights": highlights,
            "image_url": placeholder_url
        })

    return projects


def extract_all_experience(raw_text: str) -> List[Dict[str, Any]]:
    """
    Extracts ALL work experiences and internships from resume text.
    """
    experiences: List[Dict[str, Any]] = []
    if not raw_text:
        return experiences

    # 1. Locate Experience section
    exp_section_match = re.search(
        r'(?i)(?:work experience|professional experience|experience|employment history|internships?)[\s\:\n\r]+(.*?)(?=\n\s*(?:projects?|education|academic background|certifications?|skills?|achievements?|publications?|\Z))',
        raw_text,
        re.DOTALL
    )
    section_text = exp_section_match.group(1).strip() if exp_section_match else ""
    if not section_text:
        # Fallback: scan whole text for role patterns
        section_text = raw_text

    # 2. Split by blocks
    blocks = re.split(r'\n\s*\n+|(?<=\n)(?=[A-Z0-9][\w\s\-\,\:\(\)]+\s*(?:\||\–|\-|–|\(|202\d|201\d|Present|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec))', section_text)
    for block in blocks:
        block = block.strip()
        if len(block) < 25:
            continue
        lines = [l.strip() for l in block.split('\n') if l.strip()]
        if not lines:
            continue

        first_line = lines[0]
        if any(h in first_line.lower() for h in ['skills', 'education', 'certifications', 'projects', 'declaration', 'academic']):
            continue

        # Extract dates
        date_match = re.search(r'(?i)\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|20\d\d)\s*[\d\w\s\–\-\toPresent]+(?:\bPresent|\b20\d\d|\bCurrent)?)\b', block)
        duration_str = date_match.group(0).strip() if date_match else "Present"

        # Split company and role
        parts = re.split(r'[\–\-\|•]', first_line)
        if len(parts) >= 2:
            company = parts[0].strip()
            role = parts[1].strip()
        else:
            company = first_line[:60].strip()
            role = lines[1][:50].strip() if len(lines) > 1 and len(lines[1]) < 50 else "Software / AI Development"

        desc_lines = lines[1:] if len(lines) > 1 else lines
        description = " ".join([l.lstrip('•-* ') for l in desc_lines if not re.search(r'(?i)\b(202\d|Present)\b', l)])
        if len(description) > 350:
            description = description[:350].strip() + "..."

        experiences.append({
            "company": company,
            "role": role,
            "start_date": "",
            "end_date": duration_str,
            "location": "",
            "description": description or "Contributed to core development and software engineering pipelines."
        })

    return experiences[:6]


def extract_all_education(raw_text: str) -> List[Dict[str, Any]]:
    """
    Extracts ALL education degrees from resume text.
    """
    education_list: List[Dict[str, Any]] = []
    if not raw_text:
        return education_list

    # 1. Locate Education section
    edu_section_match = re.search(
        r'(?i)(?:education|academic background|qualifications?|academics)[\s\:\n\r]+(.*?)(?=\n\s*(?:work experience|experience|projects?|certifications?|skills?|achievements?|publications?|\Z))',
        raw_text,
        re.DOTALL
    )
    section_text = edu_section_match.group(1).strip() if edu_section_match else ""
    if not section_text:
        section_text = raw_text

    blocks = re.split(r'\n\s*\n+|(?<=\n)(?=[A-Z0-9][\w\s\-\,\:\(\)]+\s*(?:\||\–|\-|–|\(|202\d|201\d))', section_text)
    for block in blocks:
        block = block.strip()
        if len(block) < 20:
            continue
        lines = [l.strip() for l in block.split('\n') if l.strip()]
        if not lines:
            continue

        deg_match = re.search(r'(?i)(bachelor|master|b\.tech|b\.e\.|m\.tech|b\.sc|m\.sc|computer science|engineering|diploma|intermediate|high school)[^\n]*', block)
        inst_match = re.search(r'(?i)([A-Za-z\s]+(university|institute of technology|college|polytechnic|academy|school))[^\n]*', block)
        year_match = re.search(r'\b(202\d|201\d)\b', block)
        grade_match = re.search(r'(?i)(\b\d{1,2}(?:\.\d+)?\s*(?:cgpa|gpa|%))', block)

        if deg_match or inst_match:
            education_list.append({
                "institution": inst_match.group(0).strip() if inst_match else (lines[0] if len(lines[0]) < 60 else ""),
                "degree": deg_match.group(0).strip()[:80] if deg_match else "",
                "graduation_year": year_match.group(0) if year_match else "2026",
                "grade": grade_match.group(0).strip() if grade_match else ""
            })

    return education_list[:4]


def parse_resume_to_portfolio_data(file_bytes: bytes, filename: str = "resume.pdf") -> Dict[str, Any]:
    """
    Extracts text from PDF and parses candidate profile, all categorized skills,
    all projects, education, and professional experience dynamically.
    """
    extracted_text = ""
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    extracted_text += text + "\n"
    except Exception as e:
        logger.warning("PDFPlumber extraction fallback", error=str(e))
        try:
            import pypdf
            reader = pypdf.PdfReader(io.BytesIO(file_bytes))
            for page in reader.pages:
                t = page.extract_text()
                if t:
                    extracted_text += t + "\n"
        except Exception as e2:
            logger.error("All PDF extractors failed", error=str(e2))

    # Regex for Contact details
    email_match = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', extracted_text)
    phone_match = re.search(r'(\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}', extracted_text)
    github_match = re.search(r'https?://(?:www\.)?github\.com/([a-zA-Z0-9_-]+)', extracted_text)
    linkedin_match = re.search(r'https?://(?:www\.)?linkedin\.com/in/([a-zA-Z0-9_-]+)', extracted_text)
    medium_match = re.search(r'https?://(?:www\.)?medium\.com/@[a-zA-Z0-9_.-]+', extracted_text)
    site_match = re.search(r'https?://(?!github|linkedin|medium)[\w.-]+\.[a-z]{2,}', extracted_text)

    # First clean non-empty line usually represents candidate name
    lines = [l.strip() for l in extracted_text.split('\n') if l.strip()]
    candidate_name = ""
    for line in lines[:6]:
        if len(line) < 45 and not any(k in line.lower() for k in ['resume', 'curriculum', 'page', 'email', '@', 'http', 'phone', 'contact']):
            candidate_name = line
            break
    if not candidate_name and lines:
        candidate_name = lines[0]

    # Skill detection using centralized NLP ontology extractor
    tech_skills, _ = detect_skills_in_text(extracted_text)
    detected_skills = [normalize_skill(s) or s.title() for s in tech_skills]

    categorized = categorize_skills(detected_skills)

    # Headline inference from detected skills
    if categorized.get("machine_learning") or categorized.get("data_science"):
        headline = "Data Science • Machine Learning • AI Engineering"
        typing_roles = ["Data Scientist", "ML Engineer", "AI Systems Builder", "Data Analyst"]
    elif categorized.get("backend") and categorized.get("frontend"):
        headline = "Full-Stack Software & AI Engineer"
        typing_roles = ["Full-Stack Developer", "Backend Architect", "Frontend Engineer", "API Engineer"]
    elif categorized.get("backend"):
        headline = "Backend & Systems Engineer"
        typing_roles = ["Backend Developer", "API Engineer", "Systems Architect"]
    elif categorized.get("frontend"):
        headline = "Frontend & UI/UX Engineer"
        typing_roles = ["Frontend Developer", "React Engineer", "UI Designer"]
    else:
        headline = "Software Engineer & Problem Solver"
        typing_roles = ["Software Engineer", "Developer", "Problem Solver"]

    # Extract ALL projects, experience, education dynamically
    all_projects = extract_all_projects(extracted_text, detected_skills)
    all_experience = extract_all_experience(extracted_text)
    all_education = extract_all_education(extracted_text)

    total_skills = len(detected_skills)
    hero_metrics = []
    if all_projects:
        hero_metrics.append({"value": f"{len(all_projects)}+", "label": "Projects Built"})
    if total_skills:
        hero_metrics.append({"value": f"{total_skills}+", "label": "Technical Skills"})

    return {
        "full_name": candidate_name,
        "email": email_match.group(0) if email_match else "",
        "phone": phone_match.group(0) if phone_match else "",
        "headline": headline,
        "bio": "",
        "skills": categorized,
        "projects": all_projects,
        "education": all_education,
        "experience": all_experience,
        "hero_badge": "✨ Open to Opportunities",
        "typing_roles": typing_roles,
        "hero_metrics": hero_metrics,
        "social_links": {
            "github": github_match.group(0) if github_match else "",
            "linkedin": linkedin_match.group(0) if linkedin_match else "",
            "twitter": "",
            "website": site_match.group(0) if site_match else "",
            "medium": medium_match.group(0) if medium_match else ""
        }
    }


# ─── 4. Groq Model for Resume Extraction ──────────────────────────────────────
from workflows.enhancer_graph import enhance_resume_content


async def ai_extract_portfolio_from_resume(raw_text: str, original_parsed: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Reuses the existing Gemini AI Resume Enhancement Pipeline (workflows.enhancer_graph)
    to extract and structure all candidate details, real projects, live links, GitHub repos,
    experience, education, and categorized skills with 100% fidelity.
    """
    if not raw_text or len(raw_text.strip()) < 50:
        return {}

    try:

        state = {
            "resume_text": raw_text,
            "jd_text": "",
            "required_skills": [],
            "strict_missing_keywords": [],
            "user_verified": {},
            "original_parsed_dict": original_parsed or {}
        }
        
        result = await enhance_resume_content(state)
        enhanced_data = result.get("enhanced_data") or {}
        if not enhanced_data:
            logger.warning("Empty enhanced_data returned by Gemini AI", context="PORTFOLIO_AI")
            return {}

        contact = enhanced_data.get("contact") or {}
        raw_skills_dict = enhanced_data.get("skills") or {}
        
        # Preserve dynamic, domain-agnostic skill categories from Gemini AI
        categorized_skills = categorize_skills(raw_skills_dict if raw_skills_dict else flat_skills)

        # Structure projects matching portfolio model
        clean_projects = []
        for p in enhanced_data.get("projects", []):
            title = (p.get("title") or p.get("name") or "").strip()
            if not title or title.lower().startswith("http") or len(title) < 3:
                continue

            raw_highlights = p.get("highlights") or []
            desc = " ".join(raw_highlights) if isinstance(raw_highlights, list) else str(raw_highlights)
            if not desc and p.get("description"):
                desc = p.get("description")

            clean_desc = clean_project_description(desc, title=title)
            techs = p.get("technologies") or []
            cat_tag = " · ".join(techs[:3]).upper() if techs else "PROJECT"

            smart_metrics = extract_smart_metrics(title, clean_desc, raw_highlights if isinstance(raw_highlights, list) else [])

            clean_projects.append({
                "title": title,
                "category": cat_tag,
                "year": p.get("dates") or "2026",
                "description": clean_desc,
                "technologies": techs,
                "live_url": p.get("link") or p.get("live_url") or "",
                "github_url": p.get("github") or p.get("github_url") or "",
                "notes_url": "",
                "highlights": smart_metrics
            })

        # Structure experience matching portfolio model
        clean_experience = []
        for exp in enhanced_data.get("experience", []):
            company = (exp.get("company") or "").strip()
            if not company:
                continue
            exp_hl = exp.get("highlights") or []
            exp_desc = " ".join(exp_hl) if isinstance(exp_hl, list) else str(exp_hl)

            clean_experience.append({
                "company": company,
                "role": exp.get("role") or exp.get("title") or "Software Engineer",
                "start_date": "",
                "end_date": exp.get("dates") or exp.get("duration") or "Present",
                "location": exp.get("location") or "",
                "description": exp_desc or "Contributed to core development and engineering tasks."
            })

        # Structure education matching portfolio model
        clean_education = []
        for edu in enhanced_data.get("education", []):
            inst = (edu.get("institution") or "").strip()
            if not inst:
                continue
            clean_education.append({
                "institution": inst,
                "degree": edu.get("degree") or "",
                "field_of_study": "",
                "graduation_year": edu.get("dates") or edu.get("year") or "2026",
                "grade": edu.get("details") or edu.get("score") or ""
            })

        full_name = contact.get("full_name") or enhanced_data.get("full_name") or ""
        headline = enhanced_data.get("target_role") or ""
        bio = enhanced_data.get("summary") or ""
        location = contact.get("location") or ""

        logger.debug("AI portfolio extraction complete",
            name=full_name, headline=headline, projects=len(clean_projects))

        return {
            "full_name": full_name,
            "headline": headline,
            "bio": bio,
            "email": contact.get("email") or "",
            "phone": contact.get("phone") or "",
            "location": location,
            "github_url": contact.get("github") or "",
            "linkedin_url": contact.get("linkedin") or "",
            "website_url": contact.get("portfolio") or "",
            "skills": categorized_skills,
            "projects": clean_projects,
            "experience": clean_experience,
            "education": clean_education
        }
    except Exception as e:
        logger.warning("Enhancer graph integration fallback", error=str(e))
        return {}


_LEGACY_PORTFOLIO_DUMMIES = (
    "careerpilotai demo",
    "careershala demo",
    "careershalaai demo",
    "sentiment & emotion analysis system",
    "sentiment and emotion analysis system",
    "diabetes prediction & clinical risk assessment",
    "diabetes prediction",
    "sample project",
    "dummy project",
)


def _has_corrupt_portfolio_projects(projects: List[Dict[str, Any]]) -> bool:
    """Detect cached projects with URL titles, link clutter, or oversized badge values."""
    for p in projects:
        t = (p.get("title") or "").strip().lower()
        d = (p.get("description") or "").strip()
        c = (p.get("category") or "").strip().upper()
        if (
            t.startswith("http")
            or t.startswith("www.")
            or c in ("GITHUB", "LINK", "LIVE")
            or "live demo:" in d.lower()
            or "github:" in d.lower()
        ):
            return True
        for h in p.get("highlights") or []:
            if isinstance(h, dict) and len(str(h.get("value") or "").strip()) > 15:
                return True
    return False


def _filter_legacy_dummies(projects: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        p
        for p in projects
        if not any(dummy in (p.get("title") or "").lower() for dummy in _LEGACY_PORTFOLIO_DUMMIES)
    ]


async def build_or_sync_user_portfolio(
    user_id: str,
    sync_from_resume: bool,
    portfolio_repo: Any,
) -> Dict[str, Any]:
    """Fetch existing portfolio or build/sync one from the user's primary parsed resume."""
    import os
    from sqlalchemy import select
    from config.db import get_pg_session_factory
    from models.tables import User, Resume

    user_doc = None
    resume_doc = None
    async with get_pg_session_factory()() as session:
        u_row = (await session.execute(select(User).where(User.id == str(user_id)))).scalar_one_or_none()
        if u_row:
            user_doc = {c.name: getattr(u_row, c.name) for c in User.__table__.columns}
            user_doc["_id"] = u_row.id

        r_row = (
            await session.execute(
                select(Resume)
                .where(Resume.user_id == str(user_id), Resume.status == "parsed")
                .order_by(Resume.is_primary.desc(), Resume.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if not r_row:
            r_row = (
                await session.execute(
                    select(Resume)
                    .where(Resume.user_id == str(user_id))
                    .order_by(Resume.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        if r_row:
            resume_doc = {c.name: getattr(r_row, c.name) for c in Resume.__table__.columns}
            resume_doc["_id"] = r_row.id

    stored_resume_url = ""
    if user_doc:
        stored_resume_url = user_doc.get("profile_resume_url") or user_doc.get("resume_url") or ""
    if not stored_resume_url and resume_doc:
        stored_resume_url = resume_doc.get("file_url") or ""

    doc = await portfolio_repo.get_by_user_id(str(user_id))
    existing_projects = doc.get("projects") or [] if doc else []
    has_corrupt_projects = _has_corrupt_portfolio_projects(existing_projects)

    if doc and not sync_from_resume and not has_corrupt_projects:
        if stored_resume_url and not doc.get("resume_file_url"):
            doc["resume_file_url"] = stored_resume_url
        if user_doc and user_doc.get("profile_picture") and not doc.get("avatar_url"):
            doc["avatar_url"] = user_doc.get("profile_picture")

        cleaned_projects = _filter_legacy_dummies(existing_projects)
        doc["projects"] = cleaned_projects
        if doc.get("skills"):
            doc["skills"] = sanitize_portfolio_skills(doc["skills"])

        if len(cleaned_projects) >= 1:
            doc["_id"] = str(doc["_id"])
            return {"status": "success", "data": doc}

    parsed = resume_doc.get("parsed_data", {}) if resume_doc else {}
    raw_text = parsed.get("raw_text", "") if isinstance(parsed, dict) else ""
    if not raw_text and resume_doc:
        raw_text = resume_doc.get("extracted_text") or resume_doc.get("raw_text") or ""

    if not raw_text and resume_doc and resume_doc.get("storage_path"):
        sp = resume_doc.get("storage_path")
        if os.path.exists(sp):
            try:
                from utils.pdf_extractor import extract_text_from_pdf_sync
                with open(sp, "rb") as f:
                    raw_text = extract_text_from_pdf_sync(f.read())
            except Exception:
                pass

    contact_info = parsed.get("contact_info", {}) if isinstance(parsed, dict) else {}

    ai_data: Dict[str, Any] = {}
    has_parsed_projects = bool(parsed and parsed.get("projects"))
    if raw_text and (sync_from_resume or not has_parsed_projects):
        try:
            ai_data = await ai_extract_portfolio_from_resume(
                raw_text,
                original_parsed=parsed if isinstance(parsed, dict) else None,
            )
        except Exception as e:
            logger.warning("AI resume extraction fallback", error=str(e))

    # Skills
    all_skills: List[str] = []
    if ai_data.get("skills"):
        categorized = ai_data["skills"]
        all_skills = [s for v in categorized.values() for s in (v if isinstance(v, list) else [])]
    else:
        if parsed:
            all_skills = parsed.get("skills", []) or parsed.get("technical_skills", [])
        elif resume_doc:
            all_skills = resume_doc.get("skills", [])
        categorized = categorize_skills(all_skills if isinstance(all_skills, list) else [])

    # Projects
    if ai_data.get("projects"):
        projects_list = ai_data["projects"]
    else:
        projects_list = []
        for p in (parsed.get("projects") or [] if isinstance(parsed, dict) else []):
            p_tech = p.get("technologies") or []
            projects_list.append({
                "title": p.get("name") or p.get("title") or "Project",
                "description": p.get("description") or "",
                "technologies": p_tech,
                "live_url": p.get("url") or "",
                "github_url": p.get("github_url") or "",
                "notes_url": "",
                "image_url": "",
                "category": " · ".join(p_tech[:3]).upper() if p_tech else "PROJECT",
                "year": "2026",
                "highlights": [],
            })
        if raw_text:
            for rp in extract_all_projects(raw_text, all_skills if isinstance(all_skills, list) else []):
                if not any(p["title"].lower() == rp["title"].lower() for p in projects_list):
                    projects_list.append(rp)

    projects_list = _filter_legacy_dummies(projects_list)

    # Experience
    if ai_data.get("experience"):
        experience_list = ai_data["experience"]
    else:
        experience_list = []
        for exp in (parsed.get("work_experience") or [] if isinstance(parsed, dict) else []):
            experience_list.append({
                "company": exp.get("company") or "",
                "role": exp.get("title") or "Software / AI Development",
                "start_date": exp.get("start_date") or "",
                "end_date": exp.get("end_date") or "Present",
                "location": exp.get("location") or "",
                "description": exp.get("description") or "",
            })
        if raw_text:
            for rexp in extract_all_experience(raw_text):
                if not any(e["company"].lower() == rexp["company"].lower() for e in experience_list):
                    experience_list.append(rexp)

    # Education
    if ai_data.get("education"):
        education_list = ai_data["education"]
    else:
        education_list = []
        for edu in (parsed.get("education") or [] if isinstance(parsed, dict) else []):
            education_list.append({
                "institution": edu.get("institution") or "",
                "degree": edu.get("degree") or edu.get("field_of_study") or "",
                "field_of_study": edu.get("field_of_study") or "",
                "graduation_year": str(edu.get("end_year") or "2026"),
                "grade": str(edu.get("gpa") or "") if edu.get("gpa") else "",
            })
        if raw_text:
            for redu in extract_all_education(raw_text):
                if not any(ed["institution"].lower() == redu["institution"].lower() for ed in education_list):
                    education_list.append(redu)

    candidate_name = (
        (user_doc.get("full_name") if user_doc else None)
        or ai_data.get("full_name")
        or (parsed.get("full_name") if isinstance(parsed, dict) else None)
        or (user_doc.get("email").split("@")[0].title() if user_doc and user_doc.get("email") else None)
        or "Developer"
    )
    slug = candidate_name.lower().replace(" ", "-").replace(".", "-")

    headline = (user_doc.get("headline") if user_doc else "") or ai_data.get("headline") or ""
    if not headline:
        if categorized.get("machine_learning") or categorized.get("data_science"):
            headline = "Data Science • Machine Learning • AI Engineering"
        elif categorized.get("backend") and categorized.get("frontend"):
            headline = "Full-Stack Software & AI Engineer"
        elif categorized.get("backend"):
            headline = "Backend & Systems Engineer"
        else:
            headline = "Software Engineer • Full Stack & AI"

    resolved_bio = (
        (user_doc.get("bio") if user_doc else None)
        or ai_data.get("bio")
        or (parsed.get("summary") if isinstance(parsed, dict) else None)
        or ""
    )
    resolved_location = (
        ai_data.get("location")
        or (user_doc.get("location") if user_doc else None)
        or contact_info.get("location")
        or ""
    )

    github_link = ai_data.get("github_url") or contact_info.get("github") or ""
    if not github_link and user_doc and user_doc.get("github_username"):
        gh = user_doc["github_username"]
        github_link = gh if gh.startswith("http") else f"https://github.com/{gh}"

    linkedin_link = ai_data.get("linkedin_url") or contact_info.get("linkedin") or (user_doc.get("linkedin_url") if user_doc else "") or ""
    website_link = ai_data.get("website_url") or contact_info.get("portfolio") or (user_doc.get("website") if user_doc else "") or ""

    dyn_typing_roles = [headline] if headline else []
    if categorized.get("backend") and categorized.get("frontend"):
        dyn_typing_roles.append("Full-Stack Developer")
    if categorized.get("machine_learning") or categorized.get("data_science"):
        dyn_typing_roles.append("AI & Machine Learning Engineer")
    if not dyn_typing_roles:
        dyn_typing_roles = ["Software Engineer"]

    dyn_metrics = []
    if projects_list:
        dyn_metrics.append({"value": f"{len(projects_list)}+", "label": "Projects Built"})
    if all_skills:
        dyn_metrics.append({"value": f"{len(all_skills)}+", "label": "Technical Skills"})

    existing_social = (doc.get("social_links") or {}) if doc else {}
    auto_data = {
        "user_id": str(user_id),
        "username": (doc.get("username") if doc else None) or slug,
        "full_name": candidate_name,
        "headline": headline,
        "bio": resolved_bio,
        "email": ai_data.get("email") or contact_info.get("email") or (user_doc.get("email") if user_doc else "") or "",
        "phone": ai_data.get("phone") or contact_info.get("phone") or (user_doc.get("phone") if user_doc else "") or "",
        "location": resolved_location,
        "avatar_url": (doc.get("avatar_url") if doc else None) or (user_doc.get("profile_picture") if user_doc else "") or (user_doc.get("avatar_url") if user_doc else "") or "",
        "resume_file_url": stored_resume_url,
        "hero_badge": (doc.get("hero_badge") if doc else None) or "✨ Open to Opportunities",
        "typing_roles": dyn_typing_roles,
        "hero_metrics": dyn_metrics,
        "social_links": {
            "github": github_link or existing_social.get("github", ""),
            "linkedin": linkedin_link or existing_social.get("linkedin", ""),
            "twitter": existing_social.get("twitter", ""),
            "website": website_link or existing_social.get("website", ""),
            "medium": existing_social.get("medium", ""),
        },
        "skills": sanitize_portfolio_skills(categorized),
        "projects": projects_list,
        "experience": experience_list,
        "education": education_list,
        "theme_id": (doc.get("theme_id") if doc else "") or "glassmorphic_pro",
        "is_published": bool(doc.get("is_published", False)) if doc else False,
    }

    if not doc or has_corrupt_projects or sync_from_resume:
        await portfolio_repo.upsert_profile(str(user_id), auto_data)

    return {"status": "success", "data": auto_data}
