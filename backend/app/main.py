from contextlib import asynccontextmanager
import json
from pathlib import Path
import logging
import os
import sys
import tempfile
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(ROOT_DIR / ".env")
load_dotenv(BACKEND_DIR / ".env")

from app.auth import get_current_user, provision_admin
from app.db import get_db_connection
from app.parser.extract import read_resume, parse_text
from app.routes.admin import router as admin_router
from app.routes.auth import router as auth_router
from app.routes.candidate import router as candidate_router
from app.routes.matching import router as matching_router
from matching.embeddings import warmup_embedding_engine

MAX_MB = int(os.getenv("MAX_UPLOAD_MB") or "10")
ALLOWED = {".pdf", ".docx"}
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        backend = warmup_embedding_engine()
        logger.info("Embedding engine warmed up: %s", backend)
    except Exception as exc:
        logger.warning("Embedding warmup skipped: %s", exc)
    if os.getenv("ADMIN_EMAIL") and os.getenv("ADMIN_PASSWORD"):
        try:
            provision_admin()
        except Exception as exc:
            logger.warning("Admin startup provisioning skipped: %s", exc)
    yield


app = FastAPI(title="Recruitment Copilot API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5500",
        "http://127.0.0.1:5500",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:8001",
        "http://127.0.0.1:8001",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(candidate_router)
app.include_router(admin_router)
app.include_router(matching_router)


@app.get("/health")
def health():
    return {"status": "ok", "service": "Recruitment Copilot API"}


def _build_extraction_summary(parsed: dict) -> dict:
    """Summarize which structured resume fields were extracted vs missing without inventing accuracy scores."""
    field_checks = [
        ("Full Name", bool((parsed.get("full_name") or "").strip())),
        ("Email", bool((parsed.get("email") or "").strip())),
        ("Phone", bool((parsed.get("phone") or "").strip())),
        ("Location", bool((parsed.get("location") or "").strip())),
        ("Professional Summary", bool((parsed.get("summary") or "").strip())),
        ("Skills", bool(parsed.get("skills"))),
        ("Education", bool(parsed.get("education_items") or parsed.get("education_text"))),
        ("Work Experience", bool(parsed.get("experience_items") or parsed.get("experience_text"))),
        ("Projects", bool(parsed.get("projects_items") or parsed.get("projects_text"))),
        ("Certifications", bool(parsed.get("certifications_items") or parsed.get("certifications_text"))),
        ("LinkedIn", bool((parsed.get("linkedin_url") or "").strip())),
        ("GitHub", bool((parsed.get("github_url") or "").strip())),
        ("Portfolio", bool((parsed.get("portfolio_url") or "").strip())),
    ]
    extracted = [label for label, present in field_checks if present]
    missing = [label for label, present in field_checks if not present]
    return {
        "extraction_status": "Completed",
        "fields_extracted": extracted,
        "fields_missing": missing,
    }


@app.post("/api/resumes/parse")
async def parse_resume(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED:
        raise HTTPException(400, "Upload a PDF or DOCX file.")
    content = await file.read()
    if not content:
        raise HTTPException(400, "The uploaded file is empty.")
    if len(content) > MAX_MB * 1024 * 1024:
        raise HTTPException(413, f"File exceeds the {MAX_MB} MB limit.")
    safe_name = (file.filename or f"resume{suffix}")[:255]
    file_type = suffix.lstrip(".")
    # Avoid trusting the uploaded filename when creating a temporary file.
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        temp_path = tmp.name
    try:
        text = read_resume(temp_path)
        if not text.strip():
            raise ValueError("No text was detected. This may be a scanned PDF.")
        parsed = parse_text(text)
        extracted_preview = text[:50000]
        extraction_summary = _build_extraction_summary(parsed)

        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO public.resumes (
                        candidate_id, file_name, file_type, upload_status,
                        extracted_text, parsed_data, parsed_at
                    )
                    VALUES (%s::uuid, %s, %s, 'parsed', %s, %s::jsonb, now())
                    RETURNING id::text AS id, created_at, parsed_at
                    """,
                    (
                        current_user["id"],
                        safe_name,
                        file_type,
                        extracted_preview,
                        json.dumps(parsed),
                    ),
                )
                saved_resume = cur.fetchone()
            conn.commit()

        return {
            "status": "parsed",
            "resume_id": saved_resume["id"] if saved_resume else None,
            "file_name": file.filename,
            "extracted_text": extracted_preview,
            "profile_data": parsed,
            "extraction_summary": extraction_summary,
        }
    except HTTPException:
        raise
    except Exception as exc:
        err_msg = str(exc) if isinstance(exc, ValueError) else f"Could not parse this resume: {type(exc).__name__}"
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO public.resumes (
                            candidate_id, file_name, file_type, upload_status, error_message
                        )
                        VALUES (%s::uuid, %s, %s, 'failed', %s)
                        """,
                        (current_user["id"], safe_name, file_type, err_msg[:500]),
                    )
                conn.commit()
        except Exception:
            pass
        raise HTTPException(422, err_msg) from exc
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass


FRONTEND_DIR = ROOT_DIR / "frontend"
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
