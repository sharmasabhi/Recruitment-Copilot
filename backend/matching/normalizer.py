"""Skill synonym dictionary and normalization utilities for Milestone 2."""

from __future__ import annotations

import re

# Canonical skill names mapped from lowercase aliases/synonyms/abbreviations.
SKILL_SYNONYMS: dict[str, str] = {
    # Programming languages
    "py": "Python",
    "python": "Python",
    "python3": "Python",
    "python 3": "Python",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ecmascript": "JavaScript",
    "es6": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "c++": "C++",
    "cpp": "C++",
    "c#": "C#",
    "csharp": "C#",
    "java": "Java",
    "golang": "Go",
    "go": "Go",
    "rust": "Rust",
    "r": "R",
    # AI / ML / Data Science
    "ml": "Machine Learning",
    "machine learning": "Machine Learning",
    "dl": "Deep Learning",
    "deep learning": "Deep Learning",
    "ai": "Artificial Intelligence",
    "artificial intelligence": "Artificial Intelligence",
    "nlp": "Natural Language Processing",
    "applied nlp": "Natural Language Processing",
    "natural language processing": "Natural Language Processing",
    "cv": "Computer Vision",
    "computer vision": "Computer Vision",
    "llm": "Large Language Models",
    "llms": "Large Language Models",
    "large language model": "Large Language Models",
    "large language models": "Large Language Models",
    "genai": "Generative AI",
    "gen ai": "Generative AI",
    "generative ai": "Generative AI",
    "rag": "Retrieval-Augmented Generation",
    "retrieval augmented generation": "Retrieval-Augmented Generation",
    "tf": "TensorFlow",
    "tensorflow": "TensorFlow",
    "pytorch": "PyTorch",
    "torch": "PyTorch",
    "keras": "Keras",
    "sklearn": "Scikit-learn",
    "scikit learn": "Scikit-learn",
    "scikit-learn": "Scikit-learn",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "scipy": "SciPy",
    "xgboost": "XGBoost",
    "lightgbm": "LightGBM",
    "hugging face": "Hugging Face",
    "huggingface": "Hugging Face",
    "transformers": "Hugging Face Transformers",
    "sentence transformers": "Sentence Transformers",
    "langchain": "LangChain",
    "data science": "Data Science",
    "ds": "Data Science",
    "data analysis": "Data Analysis",
    "data analytics": "Data Analysis",
    "eda": "Exploratory Data Analysis",
    "statistics": "Statistics",
    "statistical modeling": "Statistics",
    "mlops": "MLOps",
    # Web & API frameworks
    "html": "HTML",
    "html5": "HTML",
    "css": "CSS",
    "css3": "CSS",
    "react": "React",
    "reactjs": "React",
    "react.js": "React",
    "next": "Next.js",
    "nextjs": "Next.js",
    "next.js": "Next.js",
    "vue": "Vue.js",
    "vuejs": "Vue.js",
    "vue.js": "Vue.js",
    "angular": "Angular",
    "node": "Node.js",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "node js": "Node.js",
    "react js": "React",
    "vue js": "Vue.js",
    "next js": "Next.js",
    "express": "Express.js",
    "expressjs": "Express.js",
    "express.js": "Express.js",
    "express js": "Express.js",
    "fastapi": "FastAPI",
    "fast api": "FastAPI",
    "django": "Django",
    "flask": "Flask",
    "spring": "Spring Boot",
    "spring boot": "Spring Boot",
    "rest": "REST API",
    "rest api": "REST API",
    "restful": "REST API",
    "restful api": "REST API",
    "restful apis": "REST API",
    "graphql": "GraphQL",
    # Databases & Vector Stores
    "sql": "SQL",
    "structured query language": "SQL",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "pg": "PostgreSQL",
    "mysql": "MySQL",
    "sqlite": "SQLite",
    "mongo": "MongoDB",
    "mongodb": "MongoDB",
    "mongo db": "MongoDB",
    "scikit": "Scikit-learn",
    "nosql": "NoSQL",
    "redis": "Redis",
    "supabase": "Supabase",
    "firebase": "Firebase",
    "faiss": "FAISS",
    "chromadb": "ChromaDB",
    "chroma": "ChromaDB",
    "pinecone": "Pinecone",
    # Cloud, DevOps & Data Engineering
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "Google Cloud",
    "google cloud": "Google Cloud",
    "google cloud platform": "Google Cloud",
    "azure": "Azure",
    "microsoft azure": "Azure",
    "docker": "Docker",
    "containerization": "Docker",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "ci/cd": "CI/CD",
    "cicd": "CI/CD",
    "ci cd": "CI/CD",
    "github actions": "GitHub Actions",
    "terraform": "Terraform",
    "linux": "Linux",
    "git": "Git",
    "github": "GitHub",
    "spark": "Apache Spark",
    "apache spark": "Apache Spark",
    "pyspark": "PySpark",
    "airflow": "Apache Airflow",
    "kafka": "Apache Kafka",
    "etl": "ETL",
    # BI & Soft skills
    "power bi": "Power BI",
    "powerbi": "Power BI",
    "tableau": "Tableau",
    "excel": "Excel",
    "ms excel": "Excel",
    "communication": "Communication",
    "leadership": "Leadership",
    "teamwork": "Teamwork",
    "problem solving": "Problem Solving",
    "agile": "Agile",
    "scrum": "Scrum",
}

# Pre-compiled alias patterns sorted longest-first so multi-word/punctuated aliases match cleanly.
_ALIAS_PATTERNS: list[tuple[re.Pattern[str], str]] = []
for _alias, _canonical in sorted(SKILL_SYNONYMS.items(), key=lambda item: len(item[0]), reverse=True):
    # Skip single-letter ambiguous tokens like "r" when scanning free prose unless explicitly written cleanly.
    if len(_alias) == 1:
        pattern = re.compile(rf"(?<![A-Za-z0-9_+#.]){re.escape(_alias)}(?![A-Za-z0-9_+#.])")
    else:
        pattern = re.compile(rf"(?<![A-Za-z0-9_+#]){re.escape(_alias)}(?![A-Za-z0-9_+#])", re.IGNORECASE)
    _ALIAS_PATTERNS.append((pattern, _canonical))


# Section headings, conjunctions, and non-skill fragments that must never be emitted as skills.
_NOISE_SKILL_TOKENS: set[str] = {
    "&", "and", "or", "with", "for", "the", "a", "an", "in", "on", "of", "to", "etc", "n/a", "na", "none", "null",
    "education", "experience", "qualifications", "qualification", "requirements", "requirement",
    "skills", "skill", "required skills", "preferred skills", "optional skills", "nice to have",
    "must have", "responsibilities", "overview", "summary", "about", "role", "title", "job title",
    "degree", "bachelor", "bachelor's", "bachelors", "master", "master's", "masters", "phd", "doctorate",
    "year", "years", "yr", "yrs", "knowledge", "ability", "strong", "plus", "bonus", "preferred",
    "optional", "certification", "certifications", "projects", "background", "work", "industry",
    "computer science", "related field", "equivalent", "skills & education", "experience & education",
    "requirements & education", "qualifications & education",
}

_HEADING_FRAGMENT_RE = re.compile(
    r"^(?:skills|requirements|qualifications|experience)\s*(?:&|and)\s*(?:education|experience|skills|qualifications)$"
    r"|^&\s*(?:education|experience|skills|qualifications|requirements)\b",
    re.IGNORECASE,
)


def _clean_key(raw: str) -> str:
    text = re.sub(r"\s+", " ", (raw or "").strip()).lower()
    return text.strip(" ,;:|•·")


def is_valid_skill_token(skill: str) -> bool:
    """Return False for conjunctions, punctuation, and JD section-heading fragments like '& Education'."""
    cleaned = re.sub(r"\s+", " ", (skill or "").strip())
    if not cleaned:
        return False
    if not re.search(r"[A-Za-z0-9]", cleaned):
        return False
    low = cleaned.lower()
    if low in _NOISE_SKILL_TOKENS or _HEADING_FRAGMENT_RE.match(low):
        return False
    if low.startswith("&"):
        return False
    if re.fullmatch(r"\d+\+?(?:\s*(?:years?|yrs?))?", low):
        return False
    return True


def normalize_skill(skill: str) -> str:
    """Normalize a single skill string via the synonym dictionary, filtering noise/heading fragments."""
    raw = re.sub(r"\s+", " ", (skill or "").strip()).strip(" ,;:|•·-–—\"'")
    raw = re.sub(r"^(?:&+|and|or|plus)\s+", "", raw, flags=re.IGNORECASE).strip()
    raw = re.sub(r"\s+(?:&+|and|or)$", "", raw, flags=re.IGNORECASE).strip(" ,;:|•·-–—\"'")
    if not is_valid_skill_token(raw):
        return ""

    key = _clean_key(raw)
    if key in _NOISE_SKILL_TOKENS:
        return ""
    if key in SKILL_SYNONYMS:
        return SKILL_SYNONYMS[key]

    # Try stripping parenthetical notes like "Python (NumPy/Pandas)" or "ML (Scikit-learn)"
    base = re.sub(r"\s*\([^)]*\)\s*", " ", key).strip()
    if not is_valid_skill_token(base):
        return ""
    if base in SKILL_SYNONYMS:
        return SKILL_SYNONYMS[base]

    # Try punctuation-normalized key (e.g. "Node JS" -> "node js" / "nodejs")
    compact = re.sub(r"[.\-_/]+", " ", key)
    compact = re.sub(r"\s+", " ", compact).strip()
    if compact in SKILL_SYNONYMS:
        return SKILL_SYNONYMS[compact]
    nospace = compact.replace(" ", "")
    if nospace in SKILL_SYNONYMS:
        return SKILL_SYNONYMS[nospace]

    # Preserve sensible capitalization for unknown skills.
    if raw.isupper() and len(raw) <= 6:
        return raw
    return " ".join(part if part.isupper() and len(part) <= 5 else part.capitalize() for part in raw.split())


def normalize_skills(skills: list[str] | tuple[str, ...] | set[str] | None) -> list[str]:
    """Normalize and deduplicate a collection of skills while preserving first-seen order."""
    if not skills:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in skills:
        norm = normalize_skill(str(item))
        if not norm:
            continue
        low = norm.lower()
        if low not in seen:
            seen.add(low)
            result.append(norm)
    return result


def extract_skills_from_text(text: str) -> list[str]:
    """Extract and normalize known technical/domain skills mentioned in free text."""
    if not text or not text.strip():
        return []

    found: list[tuple[int, str]] = []
    # Avoid matching "C" inside "CI/CD" or "C++" or "C#", and avoid matching "Java" inside "JavaScript".
    for pattern, canonical in _ALIAS_PATTERNS:
        for match in pattern.finditer(text):
            # Guard against "Go" matching common English verb "go" unless capitalized as Go/Golang.
            if canonical == "Go" and match.group(0).lower() == "go":
                token = match.group(0)
                if token != "Go" and "golang" not in text.lower():
                    continue
            # Guard against "R" matching arbitrary lowercase 'r'
            if canonical == "R" and match.group(0) != "R":
                continue
            found.append((match.start(), canonical))

    found.sort(key=lambda pair: pair[0])
    return normalize_skills([canonical for _, canonical in found])
