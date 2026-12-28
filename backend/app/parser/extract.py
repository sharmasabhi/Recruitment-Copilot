import io
import json
import os
from pathlib import Path
import re
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
import fitz
from docx import Document

EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
PHONE_RE = re.compile(r"(?:\+?\d[\d\s().-]{7,}\d)")
YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
DATE_RANGE_RE = re.compile(
    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\b(?:19|20)\d{2}\b)"
    r"\s*[–—\-to]+\s*"
    r"(Present|Current|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\b(?:19|20)\d{2}\b)",
    re.I,
)

SKILL_WORDS = [
    "python", "java", "javascript", "typescript", "c", "c++", "c#", "go", "rust", "sql", "html", "css",
    "react", "next.js", "node.js", "express", "fastapi", "django", "flask", "spring boot", "rest api",
    "mongodb", "postgresql", "mysql", "redis", "supabase", "firebase", "aws", "azure", "google cloud",
    "docker", "kubernetes", "git", "github", "github actions", "ci/cd", "celery", "apache kafka",
    "prometheus", "grafana", "excel", "power bi", "tableau", "communication", "leadership", "teamwork",
    "customer support", "sales", "problem solving", "data analysis", "machine learning", "deep learning",
    "nlp", "applied nlp", "transformers", "pytorch", "tensorflow", "scikit-learn", "langchain", "faiss",
    "chromadb", "pandas", "numpy", "generative ai", "large language models",
]

SECTION_PATTERNS = {
    "summary": r"(?im)^\s*(summary|professional summary|professional profile|about|objective|profile)\s*:?\s*$",
    "skills": r"(?im)^\s*(skills|technical skills|core competencies|skills & technologies)\s*:?\s*$",
    "education": r"(?im)^\s*(education|academic background|academics)\s*:?\s*$",
    "experience": r"(?im)^\s*(experience|work experience|professional experience|employment|internships?)\s*:?\s*$",
    "projects": r"(?im)^\s*(projects|key projects|selected projects|personal projects|academic projects)\s*:?\s*$",
    "certifications": r"(?im)^\s*(certifications|certifications & awards|certificates|courses|licenses)\s*:?\s*$",
    "languages": r"(?im)^\s*(languages)\s*:?\s*$",
    "contact": r"(?im)^\s*(contact|contact information)\s*:?\s*$",
}


def _append_unique_lines(lines: list[str], seen: set[str], raw_text: str | None) -> None:
    if not raw_text:
        return
    for raw_line in str(raw_text).replace("\r\n", "\n").replace("\r", "\n").splitlines():
        clean = re.sub(r"[ \t]+", " ", raw_line).strip()
        if clean and clean not in seen:
            seen.add(clean)
            lines.append(clean)


def _extract_xml_lines(root_element) -> list[str]:
    """Extract paragraph-grouped lines from an OOXML element (including w:txbxContent text boxes & shapes)."""
    if root_element is None:
        return []
    extracted: list[str] = []

    def _collect_paragraph_text(p_elem) -> str:
        chunks: list[str] = []

        def _walk_inline(node) -> None:
            for ch in node:
                tag = getattr(ch, "tag", "")
                if not isinstance(tag, str):
                    continue
                local = tag.rsplit("}", 1)[-1]
                if local in {"Fallback", "txbxContent", "drawing", "pict", "tbl", "p"}:
                    continue
                if local == "t" and ch.text:
                    chunks.append(ch.text)
                elif local == "tab":
                    chunks.append(" ")
                elif local in {"br", "cr"}:
                    chunks.append("\n")
                else:
                    _walk_inline(ch)

        _walk_inline(p_elem)
        return "".join(chunks).strip()

    def _walk(elem) -> None:
        tag = getattr(elem, "tag", "")
        if not isinstance(tag, str):
            return
        local = tag.rsplit("}", 1)[-1]
        if local == "Fallback":
            return
        if local == "p":
            txt = _collect_paragraph_text(elem)
            if txt:
                extracted.append(txt)
            # Recurse into embedded containers (text boxes, shapes, drawings, nested tables) inside this paragraph
            for child in elem:
                ctag = getattr(child, "tag", "")
                clocal = ctag.rsplit("}", 1)[-1] if isinstance(ctag, str) else ""
                if clocal not in {"rPr", "pPr", "t", "br", "cr", "tab"}:
                    _walk(child)
            return
        for child in elem:
            _walk(child)

    _walk(root_element)
    return extracted


def _extract_table_lines(table, out: list[str], seen: set[str]) -> None:
    for row in getattr(table, "rows", []):
        for cell in getattr(row, "cells", []):
            for p in getattr(cell, "paragraphs", []):
                _append_unique_lines(out, seen, p.text)
            for nested in getattr(cell, "tables", []):
                _extract_table_lines(nested, out, seen)


def _extract_section_part_lines(part, out: list[str], seen: set[str]) -> None:
    if part is None:
        return
    for p in getattr(part, "paragraphs", []):
        _append_unique_lines(out, seen, p.text)
    for tbl in getattr(part, "tables", []):
        _extract_table_lines(tbl, out, seen)
    for line in _extract_xml_lines(getattr(part, "_element", None)):
        _append_unique_lines(out, seen, line)


def extract_text_from_docx(file_bytes: bytes) -> str:
    """Extract full readable text from DOCX paragraphs, tables, headers/footers, and XML text boxes."""
    if not file_bytes:
        raise ValueError("The uploaded DOCX file is empty.")

    lines: list[str] = []
    seen: set[str] = set()

    try:
        doc = Document(io.BytesIO(file_bytes))
    except Exception as exc:
        if isinstance(exc, zipfile.BadZipFile):
            raise ValueError("Invalid DOCX file. Please upload a valid .docx document.") from exc
        raise ValueError(f"Could not open DOCX document: {type(exc).__name__}") from exc

    # 1. Headers across sections (often hold candidate name, email, phone, links)
    for section in doc.sections:
        for hdr in (section.header, section.first_page_header, section.even_page_header):
            _extract_section_part_lines(hdr, lines, seen)

    # 2. All XML <w:p>/<w:t> nodes inside doc.element.body in true document order (paragraphs, tables, text boxes, shapes)
    for line in _extract_xml_lines(doc.element.body):
        _append_unique_lines(lines, seen, line)

    # 3. Body paragraphs & tables (safety pass for any custom python-docx nodes)
    for paragraph in doc.paragraphs:
        _append_unique_lines(lines, seen, paragraph.text)
    for table in doc.tables:
        _extract_table_lines(table, lines, seen)

    # 5. Footers across sections
    for section in doc.sections:
        for ftr in (section.footer, section.first_page_footer, section.even_page_footer):
            _extract_section_part_lines(ftr, lines, seen)

    # 6. Defensive OOXML zip scan across word/*.xml in case diagrams/embedded parts hold text
    if not lines:
        try:
            with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
                for name in sorted(zf.namelist()):
                    if name.startswith("word/") and name.endswith(".xml"):
                        xml_root = ET.fromstring(zf.read(name))
                        for line in _extract_xml_lines(xml_root):
                            _append_unique_lines(lines, seen, line)
        except Exception:
            pass

    return "\n".join(lines)


def read_resume(path: str) -> str:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        with fitz.open(p) as doc:
            return "\n".join(page.get_text() for page in doc)
    if suffix == ".docx":
        return extract_text_from_docx(p.read_bytes())
    raise ValueError("Only PDF and DOCX files are supported.")


def _extract_sections(text: str) -> dict[str, str | None]:
    matches: list[tuple[int, int, str]] = []
    for key, pattern in SECTION_PATTERNS.items():
        for m in re.finditer(pattern, text):
            matches.append((m.start(), m.end(), key))
    matches.sort(key=lambda item: item[0])

    sections: dict[str, str | None] = {k: None for k in SECTION_PATTERNS}
    for idx, (_start, end, key) in enumerate(matches):
        next_start = matches[idx + 1][0] if idx + 1 < len(matches) else len(text)
        body = text[end:next_start].strip()[:8000]
        if body and sections[key] is None:
            sections[key] = body
    return sections


def _lines_from_section(section_text: str | None) -> list[str]:
    if not section_text:
        return []
    return [line.strip(" \t•-*") for line in section_text.splitlines() if line.strip(" \t•-*")]


def _parse_education(section_text: str | None) -> list[dict]:
    lines = _lines_from_section(section_text)
    if not lines:
        return []

    degree_kw = re.compile(r"\b(ph\.?d|doctorate|m\.?s\.?|m\.?sc|m\.?tech|mba|master|b\.?s\.?|b\.?sc|b\.?tech|b\.?e\.?|bachelor|diploma)\b", re.I)
    trailing_connector_re = re.compile(r"(?:&|\band|\bin|\bof|[,/\-–—])$", re.IGNORECASE)
    school_kw_re = re.compile(r"\b(university|college|institute|school|academy|polytechnic|iit|nit|mit|stanford|harvard|berkeley|cmu)\b", re.I)
    items: list[dict] = []
    i = 0
    while i < len(lines) and len(items) < 6:
        line = lines[i]
        if degree_kw.search(line):
            degree = line.strip()[:150]
            institution = ""
            grad_year = None
            grade = None
            j = i + 1
            if (
                j < len(lines)
                and trailing_connector_re.search(degree)
                and not degree_kw.search(lines[j])
                and not school_kw_re.search(lines[j])
                and not lines[j].lower().startswith(("gpa", "cgpa", "grade", "dean"))
            ):
                degree = re.sub(r"\s+", " ", f"{degree} {lines[j].strip()}").strip()[:150]
                j += 1
            if j < len(lines) and not degree_kw.search(lines[j]) and not lines[j].lower().startswith(("gpa", "cgpa", "grade")):
                inst_line = lines[j]
                years = YEAR_RE.findall(inst_line)
                if years:
                    grad_year = int(years[-1])
                institution = re.sub(r"\s*\([^)]*\)", "", inst_line).strip()[:200]
                j += 1
            if j < len(lines) and (lines[j].lower().startswith(("gpa", "cgpa", "grade", "dean")) or "|" in lines[j]):
                grade = lines[j][:50]
                j += 1
            if grad_year is None:
                years = YEAR_RE.findall(line)
                if years:
                    grad_year = int(years[-1])
            items.append({
                "degree": degree,
                "institution": institution,
                "field_of_study": None,
                "graduation_year": grad_year,
                "grade": grade,
            })
            i = j
            continue
        i += 1

    if items:
        return items

    for line in lines[:5]:
        year_m = YEAR_RE.search(line)
        parts = [p.strip() for p in re.split(r"\s*[|–—,-]\s*", line) if p.strip()]
        items.append({
            "degree": (parts[0] if parts else line)[:150],
            "institution": (parts[1] if len(parts) > 1 else "")[:200],
            "field_of_study": None,
            "graduation_year": int(year_m.group(1)) if year_m else None,
            "grade": None,
        })
    return items


def _parse_experience(section_text: str | None) -> list[dict]:
    if not section_text:
        return []
    raw_lines = [line.strip() for line in section_text.splitlines() if line.strip()]
    if not raw_lines:
        return []

    # Group into entries whenever a line has a date range (company/dates line preceded by a job title line).
    date_indices = [idx for idx, ln in enumerate(raw_lines) if DATE_RANGE_RE.search(ln) and not ln.startswith(("•", "-", "*"))]
    if date_indices:
        items: list[dict] = []
        role_starts = []
        for d_idx in date_indices:
            start_idx = d_idx - 1 if d_idx > 0 and not raw_lines[d_idx - 1].startswith(("•", "-", "*")) else d_idx
            if not role_starts or start_idx > role_starts[-1]:
                role_starts.append(start_idx)

        for pos, r_start in enumerate(role_starts[:6]):
            r_end = role_starts[pos + 1] if pos + 1 < len(role_starts) else len(raw_lines)
            chunk = raw_lines[r_start:r_end]
            d_rel = next((idx for idx, ln in enumerate(chunk) if DATE_RANGE_RE.search(ln)), 0)
            date_line = chunk[d_rel]
            dm = DATE_RANGE_RE.search(date_line)
            start_date = dm.group(1) if dm else None
            end_date = dm.group(2) if dm else None
            if d_rel > 0:
                job_title = chunk[0].strip(" •-*")[:150]
                company_part = date_line[: dm.start()].strip(" |—–-,") if dm else date_line
            else:
                parts = [p.strip() for p in re.split(r"\s*(?:at|@|\||–|—|-)\s*", date_line[: dm.start()] if dm else date_line, maxsplit=1) if p.strip()]
                job_title = (parts[0] if parts else date_line)[:150]
                company_part = parts[1] if len(parts) > 1 else ""
            desc_lines = [ln.strip(" \t•-*") for ln in chunk[d_rel + 1 :] if ln.strip(" \t•-*")]
            items.append({
                "job_title": job_title,
                "company": company_part[:150],
                "start_date": start_date,
                "end_date": end_date,
                "description": "\n".join(desc_lines)[:2000] if desc_lines else None,
            })
        return items

    blocks = [b.strip() for b in re.split(r"\n\s*\n", section_text) if b.strip()]
    items = []
    for block in blocks[:5]:
        lines = _lines_from_section(block)
        if not lines:
            continue
        parts = [p.strip() for p in re.split(r"\s*(?:at|@|\||–|—|-)\s*", lines[0], maxsplit=1) if p.strip()]
        items.append({
            "job_title": (parts[0] if parts else lines[0])[:150],
            "company": (parts[1] if len(parts) > 1 else "")[:150],
            "start_date": None,
            "end_date": None,
            "description": "\n".join(lines[1:])[:2000] if len(lines) > 1 else None,
        })
    return items


def _parse_projects(section_text: str | None) -> list[dict]:
    if not section_text:
        return []
    raw_lines = [line.strip() for line in section_text.splitlines() if line.strip()]
    if not raw_lines:
        return []

    # Group by project header lines; wrapped bullet continuation lines stay attached to the active project.
    groups: list[list[str]] = []
    for ln in raw_lines:
        is_bullet = ln.startswith(("•", "-", "*"))
        looks_like_continuation = (
            not is_bullet
            and groups
            and (
                ln[0].islower()
                or ln.endswith(".")
                or len(ln.split()) > 10
                or not groups[-1][-1].endswith(".")
            )
            and "[" not in ln
        )
        if not is_bullet and not looks_like_continuation:
            groups.append([ln])
        else:
            if not groups:
                groups.append([ln])
            elif looks_like_continuation and len(groups[-1]) > 1:
                groups[-1][-1] = f"{groups[-1][-1]} {ln}".strip()
            else:
                groups[-1].append(ln)

    items = []
    for grp in groups[:6]:
        header = grp[0].strip(" \t•-*")
        tech = None
        tech_m = re.search(r"\[([^\]]+)\]\s*$", header)
        if tech_m:
            tech = tech_m.group(1).strip()[:400]
            header = header[: tech_m.start()].strip()
        desc_lines = [ln.strip(" \t•-*") for ln in grp[1:] if ln.strip(" \t•-*")]
        items.append({
            "project_name": header[:150],
            "description": "\n".join(desc_lines)[:2000] if desc_lines else None,
            "technologies": tech,
            "project_url": None,
        })
    return items


def _parse_certifications(section_text: str | None) -> list[dict]:
    if not section_text:
        return []
    raw_lines = [line.strip() for line in section_text.splitlines() if line.strip()]
    merged: list[str] = []
    for ln in raw_lines:
        if ln.startswith(("•", "-", "*")) or not merged:
            merged.append(ln.strip(" \t•-*"))
        else:
            merged[-1] = f"{merged[-1]} {ln}".strip()

    items = []
    for line in merged[:6]:
        year_m = YEAR_RE.search(line)
        parts = [p.strip() for p in re.split(r"\s*[|–—]\s*", line, maxsplit=1) if p.strip()]
        items.append({
            "certification_name": parts[0][:200],
            "issuing_organization": parts[1][:150] if len(parts) > 1 else None,
            "issue_date": year_m.group(1) if year_m else None,
            "credential_url": None,
        })
    return items


def _normalize_url(raw: str | None) -> str | None:
    if not raw:
        return None
    val = raw.strip().rstrip(".,;)")
    if not val:
        return None
    if val.startswith(("http://", "https://")):
        return val
    return f"https://{val}"


def enrich_structured_profile(parsed: dict | None) -> dict:
    """Attach structured contact, links, qualifications, education, experience, and projects while keeping flat keys."""
    pd = dict(parsed or {})
    edu = list(pd.get("education_items") or pd.get("education") or [])
    exp = list(pd.get("experience_items") or pd.get("experience") or [])
    proj = list(pd.get("projects_items") or pd.get("projects") or [])
    certs = list(pd.get("certifications_items") or pd.get("certifications") or [])
    skills = list(pd.get("skills") or [])

    linkedin = pd.get("linkedin_url") or (pd.get("links") or {}).get("linkedin")
    github = pd.get("github_url") or (pd.get("links") or {}).get("github")
    portfolio = pd.get("portfolio_url") or (pd.get("links") or {}).get("portfolio") or (pd.get("links") or {}).get("website")

    email = pd.get("email") or (pd.get("contact") or {}).get("email")
    phone = pd.get("phone") or (pd.get("contact") or {}).get("phone")
    location = pd.get("location") or (pd.get("contact") or {}).get("location")
    summary = pd.get("summary") or (pd.get("qualifications") or {}).get("summary")

    pd["contact"] = {
        "email": email,
        "phone": phone,
        "location": location,
    }
    pd["links"] = {
        "linkedin": linkedin,
        "github": github,
        "portfolio": portfolio,
        "website": portfolio,
    }
    pd["qualifications"] = {
        "summary": summary,
        "certifications": certs,
    }
    pd["education"] = edu
    pd["experience"] = exp
    pd["projects"] = proj
    pd["education_items"] = edu
    pd["experience_items"] = exp
    pd["projects_items"] = proj
    pd["certifications_items"] = certs
    pd["skills"] = skills
    return pd


def _llm_enrich_missing_fields(text: str, base: dict) -> dict:
    """Optionally enrich missing structured fields using OpenAI when OPENAI_API_KEY is set."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or not text.strip():
        return base
    # Skip external network call if deterministic extraction already populated core sections
    if base.get("full_name") and base.get("summary") and base.get("experience_items") and base.get("education_items"):
        return base
    try:
        prompt = (
            "Extract candidate resume details as strict JSON with keys: "
            "full_name, location, summary, skills (list), "
            "education (list of {degree, institution, graduation_year, grade}), "
            "experience (list of {job_title, company, start_date, end_date, description}), "
            "projects (list of {project_name, technologies, description, project_url}), "
            "certifications (list of {certification_name, issuing_organization, issue_date}). "
            "Return null or [] if missing.\n\nResume:\n" + text[:6000]
        )
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps({
                "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}],
            }).encode("utf-8"),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        content = payload["choices"][0]["message"]["content"]
        extra = json.loads(content)
        if not isinstance(extra, dict):
            return base
        merged = dict(base)
        for k in ("full_name", "location", "summary"):
            if not merged.get(k) and extra.get(k):
                merged[k] = str(extra[k]).strip()
        if not merged.get("skills") and isinstance(extra.get("skills"), list):
            merged["skills"] = [str(s).strip() for s in extra["skills"] if str(s).strip()]
        for dst, src in (
            ("education_items", "education"),
            ("experience_items", "experience"),
            ("projects_items", "projects"),
            ("certifications_items", "certifications"),
        ):
            if not merged.get(dst) and isinstance(extra.get(src), list):
                merged[dst] = extra[src]
        return merged
    except Exception:
        return base


def parse_text(text: str) -> dict:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    email_match = EMAIL_RE.search(text)
    phone_match = PHONE_RE.search(text)
    skills = sorted({s for s in SKILL_WORDS if re.search(r"(?<!\w)" + re.escape(s) + r"(?!\w)", text, re.I)})
    section_heading_re = re.compile(
        r"^(summary|professional summary|professional profile|objective|skills|technical skills|core competencies|education|experience|work experience|professional experience|projects|certifications|languages|contact|about)$",
        re.I,
    )
    name = None
    for line in lines[:8]:
        candidate_part = re.split(r"\s*[|•]\s*", line, maxsplit=1)[0].strip()
        if (
            candidate_part
            and len(candidate_part) <= 70
            and not EMAIL_RE.search(candidate_part)
            and not section_heading_re.match(candidate_part)
            and not re.search(r"resume|curriculum vitae|profile|phone|email", candidate_part, re.I)
            and 1 <= len(candidate_part.split()) <= 5
            and not any(ch.isdigit() for ch in candidate_part)
        ):
            name = candidate_part
            break

    loc_match = re.search(r"(?im)^\s*Location\s*:\s*(.+)$", text)
    location = loc_match.group(1).strip()[:120] if loc_match else None
    if not location:
        for hdr_line in lines[:6]:
            city_m = re.search(r"\b([A-Z][a-zA-Z .'-]+,\s*(?:[A-Z]{2}|[A-Z][a-zA-Z]+))\b", hdr_line)
            if city_m and "@" not in city_m.group(1):
                location = city_m.group(1).strip()[:120]
                break

    urls = re.findall(r"(?:https?://)?(?:www\.)?(?:linkedin\.com/in/[^\s,)]+|github\.com/[^\s,)]+)", text, re.I)
    urls += re.findall(r"https?://[^\s,)]+", text)
    linkedin_url = _normalize_url(next((u for u in urls if "linkedin.com" in u.lower()), None))
    github_url = _normalize_url(next((u for u in urls if "github.com" in u.lower()), None))
    portfolio_url = _normalize_url(next((u for u in urls if "linkedin.com" not in u.lower() and "github.com" not in u.lower()), None))

    sections = _extract_sections(text)

    base = {
        "full_name": name,
        "email": email_match.group(0) if email_match else None,
        "phone": phone_match.group(0).strip() if phone_match else None,
        "skills": skills,
        "education_text": sections["education"],
        "experience_text": sections["experience"],
        "projects_text": sections["projects"],
        "certifications_text": sections["certifications"],
        "education_items": _parse_education(sections["education"]),
        "experience_items": _parse_experience(sections["experience"]),
        "projects_items": _parse_projects(sections["projects"]),
        "certifications_items": _parse_certifications(sections["certifications"]),
        "summary": sections["summary"],
        "location": location,
        "linkedin_url": linkedin_url,
        "github_url": github_url,
        "portfolio_url": portfolio_url,
    }
    enriched = _llm_enrich_missing_fields(text, base)
    return enrich_structured_profile(enriched)
