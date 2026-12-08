"""Milestone 2 AI Candidate Matching, Ranking & Skill Gap Engine."""

from matching.evaluate import evaluate_candidate, rank_candidates
from matching.jd_parser import parse_jd_text, read_jd_file
from matching.normalizer import extract_skills_from_text, normalize_skill, normalize_skills
from matching.skill_gap import generate_skill_gap, learning_path

__all__ = [
    "evaluate_candidate",
    "generate_skill_gap",
    "learning_path",
    "extract_skills_from_text",
    "normalize_skill",
    "normalize_skills",
    "parse_jd_text",
    "rank_candidates",
    "read_jd_file",
]
