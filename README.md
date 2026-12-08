# Recruitment Copilot — Milestone 1 foundation

This starter includes a FastAPI resume parsing endpoint and the initial Supabase SQL schema. It is a foundation, not a complete recruitment app or production-ready AI parser.

## 1. Supabase setup
1. Open your Supabase project SQL Editor.
2. Review `database/schema.sql` and run it once.
3. Copy the database password into a local `.env` file (not `.env.example`).

## 2. Backend setup
From the `backend` directory:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` at the project root and replace the placeholder password. The current parsing API does not yet use the DB connection; DB persistence/auth integration is the next development stage.

Run from `backend`:

```bash
uvicorn app.main:app --reload
```

API docs: http://127.0.0.1:8000/docs
Health check: http://127.0.0.1:8000/health
Resume parsing endpoint: `POST /api/resumes/parse` (multipart field `file`).

## Current parser limitations
- PDF text extraction and DOCX paragraph extraction are included.
- Skills detection is a starter dictionary and is not an AI model.
- Education, experience, projects and certifications are returned as raw section text for candidate review; detailed record parsing is not yet implemented.
- Scanned PDFs/OCR are not supported yet.
- Auth, admin provisioning, profile persistence, file storage, and frontend integration are not yet implemented.
- Do not report a 95% accuracy result until you test against a representative resume set.

## Security
Do not commit `.env`. Never expose database passwords, Supabase service-role keys or other secrets in browser code. The SQL policies are a starting point and should be reviewed and tested before deployment.
