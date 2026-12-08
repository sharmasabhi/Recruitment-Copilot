"""Skill gap analysis and AI learning path recommendation generator for Milestone 2."""

from __future__ import annotations

from matching.normalizer import normalize_skills

CURATED_LEARNING_PATHS: dict[str, str] = {
    "Python": "Python for Data Science, APIs & Automation",
    "JavaScript": "Modern JavaScript (ES6+) & Async Web Engineering",
    "TypeScript": "TypeScript for Scalable Full-Stack Applications",
    "SQL": "Complete SQL & Relational Query Optimization",
    "PostgreSQL": "PostgreSQL Administration & Performance Tuning",
    "MySQL": "MySQL Database Design & Indexing Mastery",
    "MongoDB": "MongoDB Developer & Aggregation Pipeline Path",
    "NoSQL": "NoSQL Data Modeling & Distributed Databases",
    "Machine Learning": "Machine Learning Specialization (Supervised & Unsupervised Models)",
    "Deep Learning": "Deep Learning Specialization",
    "TensorFlow": "Deep Learning Specialization",
    "PyTorch": "Deep Learning with PyTorch & Neural Networks",
    "Keras": "Neural Networks & Deep Learning with Keras",
    "Scikit-learn": "Applied Machine Learning with Scikit-learn",
    "Natural Language Processing": "Natural Language Processing & Transformers Specialization",
    "Computer Vision": "Deep Learning for Computer Vision",
    "Large Language Models": "Generative AI & Large Language Model Engineering",
    "Generative AI": "Generative AI Systems & Prompt Engineering",
    "Retrieval-Augmented Generation": "Building Production RAG Pipelines with Vector Stores",
    "LangChain": "LLM Orchestration & Agent Workflows with LangChain",
    "Hugging Face": "NLP & Model Fine-Tuning with Hugging Face",
    "Hugging Face Transformers": "Transformer Models & Fine-Tuning with Hugging Face",
    "Sentence Transformers": "Semantic Search & Embeddings with Sentence Transformers",
    "Pandas": "Data Wrangling & Analysis with Pandas and NumPy",
    "NumPy": "Numerical Computing & Vectorization with NumPy",
    "Data Science": "Applied Data Science & Predictive Modeling",
    "Data Analysis": "Data Analytics, Visualization & Statistical Insights",
    "Statistics": "Probability & Statistical Inference for Data Science",
    "MLOps": "MLOps Engineering: Model Packaging, Serving & Monitoring",
    "AWS": "AWS Cloud Practitioner & Solutions Architect Essentials",
    "Google Cloud": "Google Cloud Core Infrastructure & Data Engineering",
    "Azure": "Microsoft Azure Fundamentals & Cloud Architecture",
    "Docker": "Docker for Developers",
    "Kubernetes": "Kubernetes for Application Developers",
    "CI/CD": "Automated CI/CD Pipelines with GitHub Actions",
    "GitHub Actions": "CI/CD Automation with GitHub Actions",
    "Terraform": "Infrastructure as Code with Terraform",
    "FastAPI": "Building High-Performance REST APIs with FastAPI",
    "Django": "Full-Stack Web APIs with Django & DRF",
    "Flask": "Python Web Services with Flask",
    "REST API": "RESTful API Design, Security & OpenAPI",
    "GraphQL": "Modern API Development with GraphQL",
    "React": "Modern React & State Management Engineering",
    "Next.js": "Production Full-Stack Apps with Next.js",
    "Node.js": "Backend Services & Event-Driven APIs with Node.js",
    "FAISS": "High-Speed Vector Similarity Search with FAISS",
    "ChromaDB": "Vector Databases & Semantic Retrieval with ChromaDB",
    "Apache Spark": "Distributed Data Processing with Apache Spark",
    "PySpark": "Big Data Engineering with PySpark",
    "Apache Airflow": "Workflow Orchestration with Apache Airflow",
    "Apache Kafka": "Event Streaming Architectures with Apache Kafka",
    "Power BI": "Business Intelligence & Interactive Dashboards with Power BI",
    "Tableau": "Data Visualization & Storytelling with Tableau",
    "Git": "Version Control & Collaborative Workflows with Git",
    "GitHub": "Collaborative Engineering & Code Review on GitHub",
    "Linux": "Linux System Administration & Shell Scripting",
}


def generate_skill_gap(
    candidate_skills: list[str] | tuple[str, ...] | set[str] | None,
    jd_skills: list[str] | tuple[str, ...] | set[str] | None,
) -> dict[str, list[str]]:
    """Compare normalized candidate skills against normalized JD skills."""
    norm_candidate = normalize_skills(list(candidate_skills or []))
    norm_jd = normalize_skills(list(jd_skills or []))

    cand_lookup = {s.lower() for s in norm_candidate}
    matched = [skill for skill in norm_jd if skill.lower() in cand_lookup]
    missing = [skill for skill in norm_jd if skill.lower() not in cand_lookup]

    return {
        "matched_skills": matched,
        "missing_skills": missing,
    }


def _dynamic_recommendation(skill: str) -> str:
    low = skill.lower()
    if any(k in low for k in ("cloud", "aws", "azure", "gcp", "kube", "docker", "devops", "deploy")):
        return f"Cloud & Infrastructure Hands-On Track: {skill}"
    if any(k in low for k in ("data", "ml", "ai", "learn", "model", "nlp", "stat", "vision", "llm")):
        return f"Applied AI & Data Engineering Bootcamp: {skill}"
    if any(k in low for k in ("sql", "db", "postgres", "mongo", "redis", "store")):
        return f"Database Engineering & Query Mastery: {skill}"
    if any(k in low for k in ("react", "vue", "angular", "css", "html", "ui", "ux", "front")):
        return f"Modern Frontend Engineering with {skill}"
    return f"Applied {skill} Fundamentals & Production Project Track"


def learning_path(missing_skills: list[str] | tuple[str, ...] | None) -> dict[str, str]:
    """Map every missing skill to a structured, actionable learning recommendation."""
    normalized_missing = normalize_skills(list(missing_skills or []))
    curated_lower = {k.lower(): v for k, v in CURATED_LEARNING_PATHS.items()}

    recommendations: dict[str, str] = {}
    for skill in normalized_missing:
        rec = curated_lower.get(skill.lower()) or _dynamic_recommendation(skill)
        recommendations[skill] = rec
    return recommendations
