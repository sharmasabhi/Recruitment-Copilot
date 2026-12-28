"""Job Description (JD) parser and requirement extractor for Milestone 2."""

from __future__ import annotations

from pathlib import Path
import re

from app.parser.extract import read_resume
from matching.normalizer import extract_skills_from_text, normalize_skills

EXPERIENCE_RE = re.compile(
    r"(\d{1,2})\s*(?:\+|plus)?\s*(?:-\s*\d{1,2}\s*)?(?:years?|yrs?)\s*(?:of\s+)?(?:experience|exp)?",
    re.IGNORECASE,
)

EDUCATION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(?:ph\.?d\.?|doctorate)\b", re.IGNORECASE), "PhD"),
    (re.compile(r"\b(?:m\.?sc\.?|m\.?tech\.?|m\.?s\.?|master(?:'s)?|mba)\b", re.IGNORECASE), "Master's"),
    (re.compile(r"\b(?:b\.?sc\.?|b\.?tech\.?|b\.?e\.?|bachelor(?:'s)?|undergraduate)\b", re.IGNORECASE), "Bachelor's"),
]

ROLE_HEADER_RE = re.compile(
    r"(?im)^\s*(?:job\s*title|role|position|title)\s*[:\-–]\s*(.+)$"
)

PREFERRED_SECTION_RE = re.compile(
    r"(?is)(?:preferred|nice\s+to\s+have|bonus|optional\s+skills)\s*[:\-]?\s*(.+)$"
)

REQUIRED_SECTION_RE = re.compile(
    r"(?im)^\s*(?:required\s+skills|technical\s+skills|core\s+skills|must\s+have(?:\s+skills)?|requirements|qualifications|skills)\s*[:\-–]\s*(.+)$"
)


def read_jd_file(path: str) -> str:
    """Read raw text from a PDF, DOCX, TXT, or Markdown job description file."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in {".pdf", ".docx"}:
        return read_resume(str(p))
    if suffix in {".txt", ".md"}:
        return p.read_text(encoding="utf-8", errors="ignore")
    raise ValueError("Unsupported JD file format. Upload PDF, DOCX, TXT, or MD.")


def _infer_role_title(text: str, explicit_title: str | None = None) -> str:
    if explicit_title and explicit_title.strip():
        return explicit_title.strip()[:120]

    header_match = ROLE_HEADER_RE.search(text)
    if header_match:
        return header_match.group(1).strip()[:120]

    for line in text.splitlines():
        clean = line.strip(" \t•-*#")
        if not clean:
            continue
        if len(clean) <= 80 and not clean.lower().startswith(("about ", "overview", "we are", "responsibilities", "requirements")):
            return clean[:120]
    return "Target Role"


def _extract_experience_years(text: str) -> int:
    matches = [int(m.group(1)) for m in EXPERIENCE_RE.finditer(text)]
    valid = [yr for yr in matches if 0 <= yr <= 25]
    return min(valid) if valid else 0


def _extract_education_requirements(text: str) -> list[str]:
    reqs: list[str] = []
    for pattern, label in EDUCATION_PATTERNS:
        if pattern.search(text) and label not in reqs:
            reqs.append(label)
    return reqs


def _extract_explicit_skill_tokens(text: str) -> list[str]:
    """Capture comma-separated skills listed under Skills/Requirements lines even if not in dictionary."""
    tokens: list[str] = []
    for line in text.splitlines():
        m = REQUIRED_SECTION_RE.match(line)
        if m and m.group(1).strip():
            # Preserve compound tokens like CI/CD while splitting spaced slashes, ampersands, and "and".
            parts = re.split(r"[,;|]+|\s+/\s+|\s+&\s+|\s+\band\b\s+", m.group(1), flags=re.IGNORECASE)
            for part in parts:
                cleaned = part.strip(" .•-*:")
                if not cleaned or cleaned.endswith(":"):
                    continue
                if 1 <= len(cleaned) <= 40 and len(cleaned.split()) <= 4:
                    tokens.append(cleaned)
    return normalize_skills(tokens)


def parse_jd_text(
    jd_text: str,
    job_role: str | None = None,
    explicit_skills: list[str] | None = None,
) -> dict:
    """Parse raw JD text into structured requirements and normalized skills."""
    text = (jd_text or "").strip()
    if not text and not explicit_skills:
        raise ValueError("Job description text cannot be empty.")

    role_title = _infer_role_title(text, job_role)
    min_years = _extract_experience_years(text)
    education_reqs = _extract_education_requirements(text)

    # Split preferred section if clearly separated at the end so required skills stay sharp.
    required_block = text
    preferred_block = ""
    pref_match = PREFERRED_SECTION_RE.search(text)
    if pref_match:
        required_block = text[: pref_match.start()].strip()
        preferred_block = pref_match.group(1).strip()

    extracted_req = extract_skills_from_text(required_block)
    explicit_line_tokens = _extract_explicit_skill_tokens(required_block)
    provided_req = normalize_skills(explicit_skills or [])

    required_skills = normalize_skills(provided_req + extracted_req + explicit_line_tokens)
    # Fallback: if preferred block held all skills (unusual formatting), promote them.
    preferred_skills = [
        s for s in extract_skills_from_text(preferred_block)
        if s.lower() not in {r.lower() for r in required_skills}
    ]
    if not required_skills and preferred_skills:
        required_skills = preferred_skills
        preferred_skills = []

    return {
        "job_role": role_title,
        "required_skills": required_skills,
        "preferred_skills": preferred_skills,
        "min_experience_years": min_years,
        "education_requirements": education_reqs,
        "raw_text": text[:20000],
    }
