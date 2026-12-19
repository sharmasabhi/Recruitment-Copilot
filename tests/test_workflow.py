"""Milestone 4 pytest workflow suite: Resume Parsing, Matching, Voice Scoring & Feedback UAT."""

from __future__ import annotations

import io
from pathlib import Path
import sys

from docx import Document

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.parser.extract import extract_text_from_docx, parse_text
from feedback_service import calculate_satisfaction_summary
from matching.evaluate import evaluate_candidate, rank_candidates
from matching.jd_parser import parse_jd_text
from matching.skill_gap import generate_skill_gap, learning_path
from voice_screener import compute_final_score, evaluate_voice_answer


def _make_sample_docx_bytes() -> bytes:
    doc = Document()
    doc.add_paragraph("Alex Morgan")
    doc.add_paragraph("alex.morgan@example.com | +1 555-234-5678")
    doc.add_paragraph("Summary")
    doc.add_paragraph("Backend Engineer experienced with Python, FastAPI, PostgreSQL, AWS, and Docker.")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Core Skills"
    table.cell(0, 1).text = "Python, SQL, Kubernetes, GitHub Actions"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_resume_parsing_docx_and_structured_fields():
    docx_bytes = _make_sample_docx_bytes()
    text = extract_text_from_docx(docx_bytes)
    assert "Alex Morgan" in text
    assert "Kubernetes" in text

    parsed = parse_text(text)
    assert parsed["full_name"] == "Alex Morgan"
    assert parsed["email"] == "alex.morgan@example.com"
    skills_lower = {s.lower() for s in parsed["skills"]}
    assert {"python", "fastapi", "postgresql", "aws", "docker", "kubernetes"}.issubset(skills_lower)


def test_jd_parsing_synonym_matching_and_skill_gap():
    jd = parse_jd_text(
        "Job Title: Data Scientist\n"
        "Experience: 3+ years experience\n"
        "Education: Bachelor's degree in Computer Science\n"
        "Required Skills: Py, ML, Postgres, AWS, TensorFlow, Docker"
    )
    assert jd["job_role"] == "Data Scientist"
    assert "Python" in jd["required_skills"]
    assert "Machine Learning" in jd["required_skills"]
    assert "PostgreSQL" in jd["required_skills"]

    gap = generate_skill_gap(["py", "sql", "aws", "ml"], jd["required_skills"])
    assert "Python" in gap["matched_skills"]
    assert "Machine Learning" in gap["matched_skills"]
    assert "AWS" in gap["matched_skills"]
    assert "TensorFlow" in gap["missing_skills"]
    assert "Docker" in gap["missing_skills"]

    recs = learning_path(gap["missing_skills"])
    assert recs["TensorFlow"] == "Deep Learning Specialization"
    assert recs["Docker"] == "Docker for Developers"

    strong_cand = {
        "id": "c-strong",
        "full_name": "Strong Candidate",
        "email": "strong@example.com",
        "skills": ["Python", "Machine Learning", "PostgreSQL", "AWS", "TensorFlow", "Docker"],
        "education": [{"degree": "Bachelor of Science", "field_of_study": "Computer Science"}],
        "experience_years": 4,
        "summary": "Senior Data Scientist deploying ML models on AWS with Docker and TensorFlow.",
    }
    weak_cand = {
        "id": "c-weak",
        "full_name": "Junior Candidate",
        "email": "junior@example.com",
        "skills": ["Excel"],
        "education": [],
        "experience_years": 0,
        "summary": "Entry level spreadsheet analyst.",
    }
    ranked = rank_candidates([weak_cand, strong_cand], jd)
    assert len(ranked) == 2
    assert ranked[0]["candidate_id"] == "c-strong"
    assert ranked[0]["matching_score"] > ranked[1]["matching_score"]
    assert ranked[0]["matching_score"] >= 85.0
    report = ranked[0]["skill_gap_report"]
    assert report["Candidate"] == "Strong Candidate"
    assert report["Job Role"] == "Data Scientist"
    assert report["Missing Skills"] == []


def test_voice_evaluation_scoring_and_final_blend():
    fluent_transcript = (
        "In my previous production backend engineering role I designed asynchronous Python "
        "microservices using FastAPI and PostgreSQL deployed inside Docker containers on AWS "
        "with automated health checks and reliable monitoring pipelines."
    )
    res_fluent = evaluate_voice_answer(fluent_transcript, ["Python", "FastAPI", "PostgreSQL", "Docker", "AWS"])
    assert res_fluent["word_count"] >= 25
    assert res_fluent["fluency_bonus"] == 10.0
    assert res_fluent["matched_keywords"] == ["Python", "FastAPI", "PostgreSQL", "Docker", "AWS"]
    assert res_fluent["missing_keywords"] == []
    assert res_fluent["voice_score"] == 100.0

    short_transcript = "Python FastAPI PostgreSQL Docker AWS"
    res_short = evaluate_voice_answer(short_transcript, ["Python", "FastAPI", "PostgreSQL", "Docker", "AWS"])
    assert res_short["word_count"] == 5
    assert res_short["fluency_bonus"] == 0.0
    assert res_short["voice_score"] == 90.0

    empty_res = evaluate_voice_answer("", ["Python", "Docker"])
    assert empty_res["voice_score"] == 0.0
    assert empty_res["word_count"] == 0

    assert compute_final_score(85.0, 95.0) == 89.0  # 0.6*85 + 0.4*95 = 51 + 38 = 89.0


def test_feedback_satisfaction_calculation():
    empty_summary = calculate_satisfaction_summary([])
    assert empty_summary["total_responses"] == 0
    assert empty_summary["satisfaction_pct"] == 0.0
    assert empty_summary["target_met"] is False

    high_summary = calculate_satisfaction_summary([5, 5, 4, 5])
    assert high_summary["total_responses"] == 4
    assert high_summary["avg_rating"] == 4.75
    assert high_summary["satisfaction_pct"] == 95.0
    assert high_summary["target_met"] is True

    low_summary = calculate_satisfaction_summary([3, 4])
    assert low_summary["avg_rating"] == 3.5
    assert low_summary["satisfaction_pct"] == 70.0
    assert low_summary["target_met"] is False
