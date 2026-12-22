"""AI Interview Answer Evaluator (GPT-4o + semantic/rubric fallback)."""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.request
from typing import Any

from matching.embeddings import compute_semantic_score

logger = logging.getLogger(__name__)


def _gpt4o_evaluate(
    question: str,
    candidate_answer: str,
    role: str,
    expected_concepts: list[str],
) -> dict[str, Any] | None:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None

    prompt = (
        f"Role: {role}\n"
        f"Question: {question}\n"
        f"Expected Concepts: {', '.join(expected_concepts)}\n"
        f"Candidate Answer: {candidate_answer}\n\n"
        "Evaluate the candidate's answer strictly and return valid JSON with keys: "
        "'score' (0-100 float), 'technical_accuracy' (0-100 float), 'clarity' (0-100 float), "
        "'completeness' (0-100 float), 'matched_concepts' (list of strings from Expected Concepts covered), "
        "'missing_concepts' (list of strings from Expected Concepts missed), 'feedback' (concise 1-2 sentence actionable feedback)."
    )
    payload = {
        "model": os.getenv("OPENAI_MODEL", "gpt-4o"),
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "You are a senior technical hiring panel evaluator. Output JSON only."},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        parsed = json.loads(body["choices"][0]["message"]["content"])
        return {
            "score": round(min(100.0, max(0.0, float(parsed.get("score", 0)))), 1),
            "technical_accuracy": round(min(100.0, max(0.0, float(parsed.get("technical_accuracy", 0)))), 1),
            "clarity": round(min(100.0, max(0.0, float(parsed.get("clarity", 0)))), 1),
            "completeness": round(min(100.0, max(0.0, float(parsed.get("completeness", 0)))), 1),
            "matched_concepts": [str(c) for c in (parsed.get("matched_concepts") or [])],
            "missing_concepts": [str(c) for c in (parsed.get("missing_concepts") or [])],
            "feedback": str(parsed.get("feedback") or "").strip(),
            "engine": "gpt-4o",
        }
    except Exception as exc:
        logger.warning("GPT-4o answer evaluation fallback triggered: %s", exc)
        return None


def _concept_present(concept: str, answer_lower: str, answer_tokens: set[str]) -> bool:
    c_low = concept.lower().strip()
    if not c_low:
        return False
    if c_low in answer_lower:
        return True
    parts = [p for p in re.findall(r"[a-z0-9+#.-]+", c_low) if len(p) >= 3]
    if not parts:
        return False
    hits = sum(1 for p in parts if p in answer_lower or p in answer_tokens)
    return hits >= max(1, (len(parts) + 1) // 2)


def evaluate_answer(
    question: str,
    candidate_answer: str,
    role: str = "Data Scientist",
    expected_concepts: list[str] | None = None,
) -> dict[str, Any]:
    """Evaluate a candidate answer using GPT-4o or semantic + concept-rubric fallback."""
    answer = (candidate_answer or "").strip()
    concepts = [str(c).strip() for c in (expected_concepts or []) if str(c).strip()]

    if not answer:
        return {
            "score": 0.0,
            "technical_accuracy": 0.0,
            "clarity": 0.0,
            "completeness": 0.0,
            "matched_concepts": [],
            "missing_concepts": concepts,
            "feedback": "No answer was submitted for this question.",
            "engine": "rubric-semantic-evaluator",
        }

    gpt_res = _gpt4o_evaluate(question, answer, role, concepts)
    if gpt_res is not None:
        return gpt_res

    answer_lower = answer.lower()
    words = re.findall(r"[a-z0-9+#./-]+", answer_lower)
    word_count = len(words)
    answer_tokens = set(words)

    matched = [c for c in concepts if _concept_present(c, answer_lower, answer_tokens)]
    missing = [c for c in concepts if c not in matched]

    concept_ratio = (len(matched) / len(concepts)) if concepts else 0.65
    sem_score, _ = compute_semantic_score(answer, f"{role} {question} {' '.join(concepts)}")

    # Technical accuracy combines expected concept hits and semantic alignment to the question.
    if word_count < 4:
        tech_acc = min(25.0, concept_ratio * 40.0)
    else:
        tech_acc = min(100.0, round(0.68 * (concept_ratio * 100.0) + 0.32 * min(100.0, sem_score * 1.15), 1))

    # Clarity rewards well-structured multi-clause explanations rather than fragmented keywords.
    sentence_count = max(1, len([s for s in re.split(r"[.!?;\n]+", answer) if len(s.strip()) >= 8]))
    length_factor = min(1.0, word_count / 32.0)
    structure_bonus = min(25.0, sentence_count * 8.0)
    clarity = min(100.0, round(25.0 + 50.0 * length_factor + structure_bonus, 1)) if word_count >= 5 else round(word_count * 5.0, 1)

    # Completeness rewards covering most expected concepts with substantive explanation depth.
    depth_factor = min(1.0, word_count / 40.0)
    completeness = min(100.0, round(0.65 * (concept_ratio * 100.0) + 0.35 * (depth_factor * 100.0), 1))

    overall = round(min(100.0, max(0.0, 0.50 * tech_acc + 0.25 * clarity + 0.25 * completeness)), 1)

    if overall >= 85.0:
        feedback = f"Strong, structured response covering key {role} concepts ({', '.join(matched[:3]) or 'core principles'})."
    elif overall >= 65.0:
        miss_hint = f" Expand on {', '.join(missing[:2])} for a stronger answer." if missing else " Add a concrete production metric or example."
        feedback = f"Solid foundational answer.{miss_hint}"
    else:
        miss_hint = f" Key missing concepts: {', '.join(missing[:3])}." if missing else ""
        feedback = f"Brief or incomplete response.{miss_hint} Provide concrete architectural details and examples."

    return {
        "score": overall,
        "technical_accuracy": tech_acc,
        "clarity": clarity,
        "completeness": completeness,
        "matched_concepts": matched,
        "missing_concepts": missing,
        "feedback": feedback,
        "engine": "rubric-semantic-evaluator",
    }


def evaluate_mcq_answer(candidate_answer: str, question_obj: dict[str, Any]) -> dict[str, Any]:
    """Deterministically grade an A/B/C/D multiple-choice selection against correct_option."""
    raw = (candidate_answer or "").strip().upper()
    selected = ""
    if raw in {"A", "B", "C", "D"}:
        selected = raw
    else:
        match = re.match(r"^\s*([A-D])(?:\b|[).:\s])", raw)
        if match:
            selected = match.group(1)

    correct = str(question_obj.get("correct_option") or "").strip().upper()
    explanation = str(question_obj.get("explanation") or "").strip()
    concepts = [str(c).strip() for c in (question_obj.get("expected_concepts") or []) if str(c).strip()]

    is_correct = bool(selected and correct and selected == correct)
    score = 100.0 if is_correct else 0.0
    if is_correct:
        feedback = f"Correct ({correct}). {explanation}".strip()
        matched = concepts
        missing: list[str] = []
    elif not selected:
        feedback = f"No option selected (correct answer: {correct}). {explanation}".strip()
        matched = []
        missing = concepts
    else:
        feedback = f"Incorrect (selected {selected}, correct answer: {correct}). {explanation}".strip()
        matched = []
        missing = concepts

    return {
        "question_type": "mcq",
        "score": score,
        "technical_accuracy": score,
        "clarity": score,
        "completeness": score,
        "is_correct": is_correct,
        "selected_option": selected or None,
        "correct_option": correct,
        "explanation": explanation,
        "matched_concepts": matched,
        "missing_concepts": missing,
        "feedback": feedback,
        "engine": "deterministic-mcq-grader",
    }
