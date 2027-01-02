from contextlib import asynccontextmanager
import json
from pathlib import Path
import logging
import os
import sys
import tempfile
import time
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

from app.auth import get_current_user, provision_admin, provision_hr_manager
from app.db import get_db_connection
from app.m4_store import ensure_milestone4_tables, log_candidate_activity
from app.parser.extract import extract_text_from_docx, parse_text, read_resume
from app.routes.admin import router as admin_router
from app.routes.ats import router as ats_router
from app.routes.auth import router as auth_router
from app.routes.candidate import router as candidate_router, sync_parsed_resume_to_profile
from app.routes.feedback import router as feedback_router
from app.routes.interview import router as interview_router
from app.routes.matching import router as matching_router
from app.routes.voice import router as voice_router
from interview.db_store import ensure_milestone3_tables
from matching.embeddings import warmup_embedding_engine

MAX_MB = int(os.getenv("MAX_UPLOAD_MB") or "10")
ALLOWED = {".pdf", ".docx"}
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MIME = "application/pdf"
ALLOWED_UPLOAD_MIMES = {
    PDF_MIME,
    DOCX_MIME,
    "application/octet-stream",
    "application/zip",
    "application/x-zip-compressed",
    "application/msword",
    "",
}
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        backend = warmup_embedding_engine()
        logger.info("Embedding engine warmed up: %s", backend)
    except Exception as exc:
        logger.warning("Embedding warmup skipped: %s", exc)
    try:
        ensure_milestone3_tables()
    except Exception as exc:
        logger.warning("Milestone 3 schema check skipped: %s", exc)
    try:
        ensure_milestone4_tables()
    except Exception as exc:
        logger.warning("Milestone 4 schema check skipped: %s", exc)
    if os.getenv("ADMIN_EMAIL") and os.getenv("ADMIN_PASSWORD"):
        try:
            provision_admin()
        except Exception as exc:
            logger.warning("Admin startup provisioning skipped: %s", exc)
    try:
        provision_hr_manager()
    except Exception as exc:
        logger.warning("HR Manager startup provisioning skipped: %s", exc)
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
app.include_router(interview_router)
app.include_router(ats_router)
app.include_router(voice_router)
app.include_router(feedback_router)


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


def _resolve_upload_suffix(filename: str | None, content_type: str | None) -> str:
    suffix = Path((filename or "").strip()).suffix.lower()
    mime = (content_type or "").split(";")[0].strip().lower()
    if suffix in ALLOWED:
        if mime and mime not in ALLOWED_UPLOAD_MIMES:
            raise HTTPException(400, "Unsupported resume MIME type. Upload a PDF or DOCX file.")
        return suffix
    if not suffix and mime == DOCX_MIME:
        return ".docx"
    if not suffix and mime == PDF_MIME:
        return ".pdf"
    raise HTTPException(400, "Upload a PDF or DOCX file.")


@app.post("/api/resumes/parse")
@app.post("/api/resumes/upload")
async def parse_resume(file: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    started = time.perf_counter()
    suffix = _resolve_upload_suffix(file.filename, file.content_type)
    content = await file.read()
    if not content:
        raise HTTPException(400, "The uploaded file is empty.")
    if len(content) > MAX_MB * 1024 * 1024:
        raise HTTPException(413, f"File exceeds the {MAX_MB} MB limit.")
    safe_name = ((file.filename or "").strip() or f"resume{suffix}")[:255]
    file_type = suffix.lstrip(".")
    temp_path: str | None = None
    try:
        if suffix == ".docx":
            text = extract_text_from_docx(content)
            if not text.strip():
                raise ValueError("No readable text was detected inside this DOCX resume.")
        else:
            # Avoid trusting the uploaded filename when creating a temporary file.
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(content)
                temp_path = tmp.name
            text = read_resume(temp_path)
            if not text.strip():
                raise ValueError("No text was detected. This may be a scanned PDF.")
        parsed = parse_text(text)
        extracted_preview = text[:50000]
        extraction_summary = _build_extraction_summary(parsed)
        duration_ms = max(1, int(round((time.perf_counter() - started) * 1000)))

        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO public.resumes (
                        candidate_id, file_name, file_type, upload_status,
                        extracted_text, parsed_data, parse_duration_ms, parsed_at
                    )
                    VALUES (%s::uuid, %s, %s, 'parsed', %s, %s::jsonb, %s, now())
                    RETURNING id::text AS id, created_at, parsed_at
                    """,
                    (
                        current_user["id"],
                        safe_name,
                        file_type,
                        extracted_preview,
                        json.dumps(parsed),
                        duration_ms,
                    ),
                )
                saved_resume = cur.fetchone()
                profile_completion = None
                if current_user.get("role") == "candidate":
                    profile_completion = sync_parsed_resume_to_profile(cur, current_user["id"], parsed, backfill_only=False)
                    log_candidate_activity(
                        cur=cur,
                        candidate_id=current_user["id"],
                        candidate_name=current_user.get("full_name") or "",
                        candidate_email=current_user.get("email") or "",
                        event_type="resume_uploaded",
                        action_label="Resume Uploaded",
                        description=f"Uploaded and parsed {safe_name}",
                    )
            conn.commit()

        return {
            "status": "parsed",
            "resume_id": saved_resume["id"] if saved_resume else None,
            "file_name": file.filename,
            "parse_duration_ms": duration_ms,
            "extracted_text": extracted_preview,
            "profile_data": parsed,
            "extraction_summary": extraction_summary,
            "profile_completion": profile_completion,
        }
    except HTTPException:
        raise
    except Exception as exc:
        err_msg = str(exc) if isinstance(exc, ValueError) else f"Could not parse this resume: {type(exc).__name__}"
        duration_ms = max(1, int(round((time.perf_counter() - started) * 1000)))
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO public.resumes (
                            candidate_id, file_name, file_type, upload_status, error_message, parse_duration_ms
                        )
                        VALUES (%s::uuid, %s, %s, 'failed', %s, %s)
                        """,
                        (current_user["id"], safe_name, file_type, err_msg[:500], duration_ms),
                    )
                conn.commit()
        except Exception:
            pass
        raise HTTPException(422, err_msg) from exc
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


FRONTEND_DIR = ROOT_DIR / "frontend"
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
