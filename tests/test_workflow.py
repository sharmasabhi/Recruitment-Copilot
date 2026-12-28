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

from app.auth import validate_registration_email
from app.parser.extract import extract_text_from_docx, parse_text
from feedback_service import calculate_satisfaction_summary
from ats import greenhouse, lever, workday, zoho
from interview.evaluator import evaluate_answer, evaluate_mcq_answer
from interview.question_generator import generate_questions
from interview.report import build_interview_report
from matching.evaluate import compute_weighted_final_score, evaluate_candidate, rank_candidates
from matching.jd_parser import parse_jd_text
from matching.skill_gap import generate_skill_gap, learning_path
from voice_screener import (
    SUPPORTED_AUDIO_EXTENSIONS,
    compute_final_score,
    evaluate_voice_answer,
    transcribe_audio_bytes,
)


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


def test_weighted_final_score_rubric_and_ranking():
    assert compute_weighted_final_score(80.0, 70.0, 60.0, 90.0) == 74.0
    assert compute_weighted_final_score(90.0, None, None, None) == 36.0

    jd = parse_jd_text(
        "Job Title: Backend Developer\n"
        "Experience: 2+ years\n"
        "Education: Bachelor's\n"
        "Required Skills: Python, FastAPI, PostgreSQL"
    )
    cand_a = {
        "id": "a",
        "full_name": "Candidate Alpha",
        "email": "a@example.com",
        "skills": ["Python", "FastAPI", "PostgreSQL"],
        "education": [{"degree": "B.S. Computer Science"}],
        "experience_years": 3,
        "interview_score": 95.0,
    }
    cand_b = {
        "id": "b",
        "full_name": "Candidate Beta",
        "email": "b@example.com",
        "skills": ["Python"],
        "education": [],
        "experience_years": 1,
        "interview_score": 50.0,
    }
    ranked = rank_candidates([cand_b, cand_a], jd, sort_by_final_score=True)
    assert ranked[0]["candidate_id"] == "a"
    assert ranked[0]["FinalScore"] > ranked[1]["FinalScore"]
    assert ranked[0]["FinalScore"] == compute_weighted_final_score(
        ranked[0]["skill_score"],
        ranked[0]["experience_score"],
        ranked[0]["education_score"],
        ranked[0]["interview_score"],
    )


def test_jd_noise_stripping_synonyms_and_learning_path():
    jd = parse_jd_text(
        "Job Title: AI Platform Engineer\n"
        "Skills & Education\n"
        "Requirements & Experience: 3+ years\n"
        "Bachelor's degree in Computer Science\n"
        "Required Skills: Py, ML, DL, JS, K8s, TF, CI/CD, & Docker, and PostgreSQL, & Education\n"
    )
    req_set = set(jd["required_skills"])
    assert "& Education" not in req_set
    assert "Education" not in req_set
    assert "&" not in req_set
    assert "and" not in req_set
    assert {"Python", "Machine Learning", "Deep Learning", "JavaScript", "Kubernetes", "TensorFlow", "CI/CD", "Docker", "PostgreSQL"}.issubset(req_set)

    cand = {
        "id": "cand-lp",
        "full_name": "Jordan Taylor",
        "email": "jordan@example.com",
        "skills": ["Py", "ML", "JS", "Docker", "& Education", "&", "---"],
        "education": [{"degree": "Bachelor of Science"}],
        "experience_years": 4,
    }
    ev = evaluate_candidate(cand, jd)
    assert "& Education" not in ev["matched_skills"]
    assert "& Education" not in ev["missing_skills"]
    assert {"Python", "Machine Learning", "JavaScript", "Docker"}.issubset(set(ev["matched_skills"]))
    assert "Kubernetes" in ev["missing_skills"]
    assert "TensorFlow" in ev["missing_skills"]
    assert ev["learning_path"]["Kubernetes"] == "Kubernetes for Application Developers"
    assert ev["skill_gap_report"]["learning_path"] == ev["learning_path"]
    assert ev["hiring_recommendation"]
    assert set(ev["score_weights"].keys()) == {"skill", "semantic", "experience", "education"}


def test_milestone3_question_generator_report_and_ats_connectors(monkeypatch):
    roles = [
        "Data Scientist",
        "Backend Developer",
        "Cloud Engineer",
        "AI Engineer",
        "Business Analyst",
        "DevOps Engineer",
    ]
    for role in roles:
        res = generate_questions(role, level="medium", count=5)
        assert res["role"] == role
        assert res["difficulty"] == "Medium"
        assert res["count"] == 5
        assert len(res["questions"]) == 5
        first_q = res["questions"][0]
        assert first_q["question"]
        assert "expected_concepts" in first_q

    mcq_res = generate_questions("Backend Developer", level="hard", count=3, question_type="mcq")
    assert mcq_res["difficulty"] == "Hard"
    assert mcq_res["questions"][0]["question_type"] == "mcq"
    assert set(mcq_res["questions"][0]["options"].keys()) == {"A", "B", "C", "D"}

    q_open = generate_questions("Data Scientist", level="medium", count=1)["questions"][0]
    ev_open = evaluate_answer(
        q_open["question"],
        "In production I monitor drift and precision recall using validation pipelines and " + " ".join(q_open["expected_concepts"]),
        role="Data Scientist",
        expected_concepts=q_open["expected_concepts"],
    )
    q_mcq = mcq_res["questions"][0]
    ev_mcq = evaluate_mcq_answer(q_mcq["correct_option"], q_mcq)
    assert ev_mcq["score"] == 100.0

    report = build_interview_report(
        {
            "id": "00000000-0000-0000-0000-000000000001",
            "candidate_name": "Test Candidate",
            "candidate_email": "test@example.com",
            "job_role": "Data Scientist",
            "difficulty": "Medium",
            "questions": [q_open, {**q_mcq, "id": 2}],
        },
        [{**ev_open, "question_id": 1, "answer": "Sample"}, {**ev_mcq, "question_id": 2, "answer": q_mcq["correct_option"]}],
    )
    assert "final_score" in report and report["final_score"] == report["Overall Score"]
    assert "recommendation" in report and report["recommendation"] == report["Recommendation"]
    assert report["recommendation"] in {"Strong Hire", "Hire", "Hold"}

    for env_key in ("GREENHOUSE_API_KEY", "LEVER_API_KEY", "WORKDAY_API_URL", "WORKDAY_TOKEN", "ZOHO_ACCESS_TOKEN"):
        monkeypatch.delenv(env_key, raising=False)

    for connector in (greenhouse, lever, workday, zoho):
        assert connector.is_live_configured() is False
        cand_res = connector.fetch_candidates()
        assert cand_res["mode"] == "sandbox"
        assert len(cand_res["candidates"]) >= 1
        upd = connector.update_candidate_status(cand_res["candidates"][0]["external_id"], "Selected / Interview Passed - Next Round", "Score 92%")
        assert upd["mode"] == "sandbox"
        assert upd["updated"] is True


def test_mp3_voice_upload_and_missing_decoder_handling(monkeypatch):
    import pytest
    import voice_screener

    assert ".mp3" in SUPPORTED_AUDIO_EXTENSIONS
    assert ".wav" in SUPPORTED_AUDIO_EXTENSIONS
    assert ".webm" in SUPPORTED_AUDIO_EXTENSIONS

    # With transcript_hint present, .mp3 audio evaluates cleanly via fallback even without ffmpeg
    txt, engine = transcribe_audio_bytes(
        b"ID3fake-mp3-bytes",
        filename="candidate_answer.mp3",
        transcript_hint="Built FastAPI microservices with Python and PostgreSQL on AWS.",
    )
    assert "FastAPI" in txt
    assert engine == "web-speech-fallback"

    # Without transcript_hint, API key, or ffmpeg, missing-decoder ValueError mentions .mp3 and ffmpeg clearly
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(voice_screener.shutil, "which", lambda _cmd: None)
    monkeypatch.setattr(voice_screener, "_get_whisper_model", lambda: None)
    monkeypatch.setattr(voice_screener, "_transcribe_via_speech_recognition", lambda _b: None)
    with pytest.raises(ValueError) as exc_info:
        transcribe_audio_bytes(b"ID3fake-mp3-bytes", filename="candidate_answer.mp3")
    assert ".mp3" in str(exc_info.value)
    assert "ffmpeg" in str(exc_info.value).lower()


def test_split_degree_title_joining():
    sample = (
        "Emily Carter\n"
        "emily.carter@example.com\n\n"
        "Education\n"
        "M.S. in Artificial Intelligence &\n"
        "Linguistics\n"
        "Stanford University (2022)\n"
    )
    parsed = parse_text(sample)
    edu_items = parsed.get("education_items") or []
    assert len(edu_items) == 1
    assert edu_items[0]["degree"] == "M.S. in Artificial Intelligence & Linguistics"
    assert edu_items[0]["institution"] == "Stanford University"
    assert edu_items[0]["graduation_year"] == 2022


def test_email_domain_typo_validation():
    import pytest
    from fastapi import HTTPException

    for bad_email, suggested in [
        ("  Jenkins@Gmail.co  ", "jenkins@gmail.com"),
        ("test@gmmail.com", "test@gmail.com"),
        ("alice@gmal.com", "alice@gmail.com"),
        ("bob@yaho.com", "bob@yahoo.com"),
        ("carol@hotmial.com", "carol@hotmail.com"),
        ("dave@outlok.com", "dave@outlook.com"),
    ]:
        with pytest.raises(HTTPException) as exc_info:
            validate_registration_email(bad_email)
        assert exc_info.value.status_code == 400
        assert f"Did you mean {suggested}?" in exc_info.value.detail

    assert validate_registration_email("  Jenkins@Gmail.COM ") == "jenkins@gmail.com"
