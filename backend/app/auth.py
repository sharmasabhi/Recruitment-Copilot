from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import smtplib
import urllib.request
import uuid
import bcrypt
from dotenv import load_dotenv
from fastapi import Depends, Header, HTTPException
import jwt
import psycopg.errors
from app.db import get_db_connection

_APP_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _APP_DIR.parent
_ROOT_DIR = _BACKEND_DIR.parent
load_dotenv(_ROOT_DIR / ".env", override=False)
load_dotenv(_BACKEND_DIR / ".env", override=False)

logger = logging.getLogger(__name__)

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
EMAIL_DOMAIN_TYPOS: dict[str, str] = {
    # Gmail typos
    "gmail.co": "gmail.com",
    "gmmail.com": "gmail.com",
    "gmal.com": "gmail.com",
    "gamil.com": "gmail.com",
    "gmail.con": "gmail.com",
    "gmail.cm": "gmail.com",
    "gmail.om": "gmail.com",
    "gmail.ocm": "gmail.com",
    "gnail.com": "gmail.com",
    "gmaill.com": "gmail.com",
    "gimail.com": "gmail.com",
    "gmai.com": "gmail.com",
    # Yahoo typos
    "yaho.com": "yahoo.com",
    "yahoo.co": "yahoo.com",
    "yahoo.con": "yahoo.com",
    "yahoo.cm": "yahoo.com",
    "yhoo.com": "yahoo.com",
    "yahho.com": "yahoo.com",
    # Outlook / Hotmail typos
    "outlok.com": "outlook.com",
    "outlook.co": "outlook.com",
    "outlook.con": "outlook.com",
    "outlook.cm": "outlook.com",
    "outllok.com": "outlook.com",
    "hotmial.com": "hotmail.com",
    "hotmail.co": "hotmail.com",
    "hotmail.con": "hotmail.com",
    "hotmail.cm": "hotmail.com",
    "homtail.com": "hotmail.com",
    # iCloud / Proton typos
    "iclod.com": "icloud.com",
    "icloud.co": "icloud.com",
    "icloud.con": "icloud.com",
    "protonmal.com": "protonmail.com",
    "protonmail.co": "protonmail.com",
    "protonmail.con": "protonmail.com",
}


def validate_registration_email(email: str) -> str:
    """Trim/lowercase candidate email, check syntax, and block common provider domain typos."""
    clean_email = (email or "").strip().lower()
    if not EMAIL_REGEX.match(clean_email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    local, _, domain = clean_email.partition("@")
    suggested_domain = EMAIL_DOMAIN_TYPOS.get(domain)
    if suggested_domain:
        raise HTTPException(
            status_code=400,
            detail=f"Did you mean {local}@{suggested_domain}? Please fix the email domain.",
        )
    return clean_email
_FALLBACK_SECRET = secrets.token_hex(32)
_REVOKED_JTIS: set[str] = set()


def _jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET", "").strip()
    return secret or _FALLBACK_SECRET


def _jwt_expires_hours() -> int:
    try:
        return max(1, int(os.getenv("JWT_EXPIRES_HOURS", "24")))
    except ValueError:
        return 24


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user: dict) -> tuple[str, int]:
    now = datetime.now(timezone.utc)
    hours = _jwt_expires_hours()
    expires_in = hours * 3600
    payload = {
        "sub": str(user["id"]),
        "email": user["email"],
        "role": user["role"],
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=hours)).timestamp()),
    }
    token = jwt.encode(payload, _jwt_secret(), algorithm="HS256")
    return token, expires_in


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=["HS256"])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Session expired. Please sign in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid authentication token.") from exc

    jti = payload.get("jti")
    if jti and jti in _REVOKED_JTIS:
        raise HTTPException(status_code=401, detail="Session has been signed out.")
    if not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Invalid authentication token.")
    return payload


def revoke_token(token: str) -> None:
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=["HS256"])
    except jwt.InvalidTokenError:
        return
    jti = payload.get("jti")
    if jti:
        _REVOKED_JTIS.add(jti)


def get_user_by_id(user_id: str) -> dict | None:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT u.id::text AS id,
                       u.full_name,
                       u.email,
                       u.role,
                       COALESCE(u.is_active, TRUE) AS is_active,
                       u.created_at,
                       COALESCE(p.profile_completion, 0) AS profile_completion,
                       p.phone,
                       p.location,
                       p.summary,
                       p.linkedin_url,
                       p.github_url,
                       p.portfolio_url
                FROM public.users u
                LEFT JOIN public.profiles p ON p.id = u.id
                WHERE u.id = %s::uuid
                """,
                (user_id,),
            )
            return cur.fetchone()


def create_candidate_user(full_name: str, email: str, password: str) -> dict:
    clean_name = full_name.strip()
    if len(clean_name) < 2:
        raise HTTPException(status_code=400, detail="Full name must be at least 2 characters.")
    clean_email = validate_registration_email(email)
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")

    pw_hash = hash_password(password)

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM public.users WHERE lower(email) = lower(%s)",
                    (clean_email,),
                )
                if cur.fetchone():
                    raise HTTPException(status_code=409, detail="An account with this email already exists.")

                # Candidate registration always forces role = 'candidate'.
                cur.execute(
                    """
                    INSERT INTO public.users (full_name, email, password_hash, role)
                    VALUES (%s, %s, %s, 'candidate')
                    RETURNING id::text AS id, full_name, email, role, created_at
                    """,
                    (clean_name, clean_email, pw_hash),
                )
                user = cur.fetchone()
            conn.commit()
    except HTTPException:
        raise
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="An account with this email already exists.") from exc

    from app.m4_store import log_candidate_activity
    log_candidate_activity(
        candidate_id=str(user["id"]),
        candidate_name=clean_name,
        candidate_email=clean_email,
        event_type="account_created",
        action_label="Created",
        description="Created candidate account",
    )

    return get_user_by_id(user["id"]) or user


def authenticate_user(email: str, password: str) -> dict:
    clean_email = email.strip().lower()
    if not clean_email or not password:
        raise HTTPException(status_code=400, detail="Email and password are required.")

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id::text AS id, full_name, email, password_hash, role,
                       COALESCE(is_active, TRUE) AS is_active, created_at
                FROM public.users
                WHERE lower(email) = lower(%s)
                LIMIT 1
                """,
                (clean_email,),
            )
            row = cur.fetchone()

    if not row or not verify_password(password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not row.get("is_active", True):
        raise HTTPException(status_code=403, detail="This account has been deactivated by an administrator.")

    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE public.users SET last_active_at = now() WHERE id = %s::uuid",
                    (row["id"],),
                )
            conn.commit()
    except Exception:
        pass

    return get_user_by_id(row["id"]) or {
        "id": row["id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row["role"],
        "created_at": row["created_at"],
    }


def change_user_password(user_id: str, current_password: str, new_password: str) -> None:
    if len(new_password) < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters.")
    if current_password == new_password:
        raise HTTPException(status_code=400, detail="New password must differ from current password.")

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT password_hash FROM public.users WHERE id = %s::uuid",
                (user_id,),
            )
            row = cur.fetchone()
            if not row or not verify_password(current_password, row["password_hash"]):
                raise HTTPException(status_code=401, detail="Current password is incorrect.")

            new_hash = hash_password(new_password)
            cur.execute(
                "UPDATE public.users SET password_hash = %s WHERE id = %s::uuid",
                (new_hash, user_id),
            )
        conn.commit()


def _is_dev_reset_mode() -> bool:
    env = (os.getenv("APP_ENV") or "development").strip().lower()
    return env not in {"prod", "production"}


def _smtp_is_configured() -> bool:
    smtp_user = (os.getenv("SMTP_USER") or "").strip()
    smtp_pass = (os.getenv("SMTP_PASS") or os.getenv("SMTP_PASSWORD") or "").strip()
    return bool(smtp_user or smtp_pass)


def _send_password_reset_email(recipient_email: str, full_name: str, reset_token: str) -> bool:
    """Send 15-minute reset code via Gmail/SMTP when configured, or Resend if set."""
    subject = "Recruitment Copilot - Password Reset Code"
    greeting = f"Hi {full_name}," if full_name else "Hi,"
    body = (
        f"{greeting}\n\n"
        f"Use this password reset code within 15 minutes:\n\n"
        f"    {reset_token}\n\n"
        f"If you did not request a password reset, you can safely ignore this email."
    )

    smtp_user = (os.getenv("SMTP_USER") or "").strip()
    smtp_pass = (os.getenv("SMTP_PASS") or os.getenv("SMTP_PASSWORD") or "").strip()
    if smtp_user or smtp_pass:
        if not smtp_user or not smtp_pass:
            logger.error("Incomplete SMTP configuration: both SMTP_USER and SMTP_PASS must be set.")
            raise HTTPException(
                status_code=500,
                detail="SMTP configuration is incomplete: both SMTP_USER and SMTP_PASS must be set.",
            )

        smtp_host = (os.getenv("SMTP_HOST") or "smtp.gmail.com").strip()
        smtp_port = int((os.getenv("SMTP_PORT") or "587").strip())
        smtp_from = (os.getenv("SMTP_FROM") or smtp_user).strip()
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = smtp_from
        msg["To"] = recipient_email
        msg.set_content(body)
        try:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as client:
                client.ehlo()
                client.starttls()
                client.ehlo()
                client.login(smtp_user, smtp_pass)
                client.send_message(msg)
            return True
        except Exception as exc:
            logger.exception(
                "SMTP password reset email failed (host=%s, port=%s, user=%s, to=%s)",
                smtp_host,
                smtp_port,
                smtp_user,
                recipient_email,
            )
            raise HTTPException(
                status_code=500,
                detail=f"Failed to send password reset email via SMTP: {exc}",
            ) from exc

    resend_key = (os.getenv("RESEND_API_KEY") or "").strip()
    if resend_key:
        sender = (os.getenv("RESEND_FROM_EMAIL") or "Recruitment Copilot <onboarding@resend.dev>").strip()
        payload = json.dumps({
            "from": sender,
            "to": [recipient_email],
            "subject": subject,
            "text": body,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=payload,
            headers={
                "Authorization": f"Bearer {resend_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return 200 <= resp.status < 300
        except Exception as exc:
            logger.exception("Resend password reset email failed for to=%s", recipient_email)
            raise HTTPException(
                status_code=500,
                detail=f"Failed to send password reset email via Resend: {exc}",
            ) from exc

    return False


def create_password_reset_request(email: str) -> dict:
    clean_email = (email or "").strip().lower()
    if not clean_email or not EMAIL_REGEX.match(clean_email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    from app.m4_store import ensure_milestone4_tables

    ensure_milestone4_tables()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, full_name, email, COALESCE(is_active, TRUE) AS is_active
                FROM public.users
                WHERE lower(email) = %s
                LIMIT 1
                """,
                (clean_email,),
            )
            user = cur.fetchone()
            if not user:
                raise HTTPException(status_code=404, detail="Unregistered Gmail")
            if not user["is_active"]:
                raise HTTPException(status_code=403, detail="This account is currently inactive.")

            raw_token = secrets.token_urlsafe(16)
            token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)

            cur.execute(
                """
                UPDATE public.password_reset_tokens
                SET used_at = now()
                WHERE user_id = %s::uuid AND used_at IS NULL
                """,
                (user["id"],),
            )
            cur.execute(
                """
                INSERT INTO public.password_reset_tokens (user_id, email, token_hash, expires_at)
                VALUES (%s::uuid, %s, %s, %s)
                """,
                (user["id"], clean_email, token_hash, expires_at),
            )
        conn.commit()

    delivered = _send_password_reset_email(user["email"], user.get("full_name") or "", raw_token)
    if delivered:
        return {
            "status": "ok",
            "message": "A 15-minute password reset code has been sent to your email address.",
            "expires_in_minutes": 15,
            "delivery": "email",
        }

    response = {
        "status": "ok",
        "message": "A 15-minute password reset code has been generated.",
        "expires_in_minutes": 15,
    }
    if not _smtp_is_configured() and _is_dev_reset_mode():
        response["dev_reset_token"] = raw_token
        response["delivery"] = "dev-mode"
    return response


def reset_user_password(email: str, token: str, new_password: str) -> None:
    clean_email = (email or "").strip().lower()
    clean_token = (token or "").strip()
    if not clean_email or not EMAIL_REGEX.match(clean_email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if not clean_token:
        raise HTTPException(status_code=400, detail="Reset code is required.")
    if len(new_password or "") < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters.")

    from app.m4_store import ensure_milestone4_tables

    ensure_milestone4_tables()
    token_hash = hashlib.sha256(clean_token.encode("utf-8")).hexdigest()

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT prt.id AS reset_id, prt.user_id, prt.expires_at, prt.used_at
                FROM public.password_reset_tokens prt
                JOIN public.users u ON u.id = prt.user_id
                WHERE lower(prt.email) = %s
                  AND prt.token_hash = %s
                  AND COALESCE(u.is_active, TRUE) = TRUE
                ORDER BY prt.created_at DESC
                LIMIT 1
                """,
                (clean_email, token_hash),
            )
            row = cur.fetchone()
            if not row or row["used_at"] is not None:
                raise HTTPException(status_code=400, detail="Invalid or already used reset code.")
            if row["expires_at"] < datetime.now(timezone.utc):
                raise HTTPException(status_code=400, detail="Reset code has expired. Please request a new one.")

            new_hash = hash_password(new_password)
            cur.execute(
                "UPDATE public.users SET password_hash = %s WHERE id = %s::uuid",
                (new_hash, row["user_id"]),
            )
            cur.execute(
                """
                UPDATE public.password_reset_tokens
                SET used_at = now()
                WHERE user_id = %s::uuid AND used_at IS NULL
                """,
                (row["user_id"],),
            )
        conn.commit()


def get_current_user(authorization: str = Header(default="")) -> dict:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentication required.")
    token = authorization[len("Bearer "):].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required.")

    payload = decode_access_token(token)
    user = get_user_by_id(payload["sub"])
    if not user:
        raise HTTPException(status_code=401, detail="User account no longer exists.")
    if not user.get("is_active", True):
        raise HTTPException(status_code=403, detail="This account has been deactivated by an administrator.")
    return user


def require_candidate(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user.get("role") != "candidate":
        raise HTTPException(status_code=403, detail="Candidate privileges required.")
    return current_user


def require_admin(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin privileges required.")
    return current_user


def require_hr_manager(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user.get("role") != "hr_manager":
        raise HTTPException(status_code=403, detail="HR Manager privileges required.")
    return current_user


def require_hr_or_admin(current_user: dict = Depends(get_current_user)) -> dict:
    if current_user.get("role") not in {"admin", "hr_manager"}:
        raise HTTPException(status_code=403, detail="HR Manager or Admin privileges required.")
    return current_user


def _ensure_role_check_constraints(cur) -> None:
    """Upgrade existing role CHECK constraints on public.users and public.profiles to allow hr_manager."""
    for tbl in ("users", "profiles"):
        cur.execute(
            """
            SELECT c.conname, pg_get_constraintdef(c.oid) AS def
            FROM pg_constraint c
            JOIN pg_class t ON t.oid = c.conrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            WHERE n.nspname = 'public'
              AND t.relname = %s
              AND c.contype = 'c'
            """,
            (tbl,),
        )
        for row in cur.fetchall():
            definition = str(row.get("def") or "")
            if "role" in definition and "hr_manager" not in definition:
                conname = row["conname"]
                cur.execute(f'ALTER TABLE public.{tbl} DROP CONSTRAINT IF EXISTS "{conname}"')
        cur.execute(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1
                    FROM pg_constraint c
                    JOIN pg_class t ON t.oid = c.conrelid
                    JOIN pg_namespace n ON n.oid = t.relnamespace
                    WHERE n.nspname = 'public'
                      AND t.relname = '{tbl}'
                      AND c.contype = 'c'
                      AND pg_get_constraintdef(c.oid) LIKE '%hr_manager%'
                ) THEN
                    ALTER TABLE public.{tbl}
                    ADD CONSTRAINT {tbl}_role_check
                    CHECK (role IN ('candidate', 'hr_manager', 'admin'));
                END IF;
            END $$;
            """
        )


def provision_hr_manager() -> dict:
    """Create or verify the default hr_manager account in public.users and public.profiles."""
    hr_email = os.getenv("HR_MANAGER_EMAIL", "hr@resume.com").strip().lower() or "hr@resume.com"
    hr_password = os.getenv("HR_MANAGER_PASSWORD", "hr123456") or "hr123456"
    hr_full_name = os.getenv("HR_MANAGER_FULL_NAME", "HR Manager").strip() or "HR Manager"

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            _ensure_role_check_constraints(cur)
            cur.execute(
                """
                SELECT id::text AS id, full_name, email, role, created_at
                FROM public.users
                WHERE lower(email) = lower(%s)
                LIMIT 1
                """,
                (hr_email,),
            )
            existing = cur.fetchone()

            if existing:
                if existing["role"] != "hr_manager":
                    cur.execute(
                        "UPDATE public.users SET role = 'hr_manager' WHERE id = %s::uuid",
                        (existing["id"],),
                    )
                cur.execute(
                    """
                    INSERT INTO public.profiles (id, full_name, email, role)
                    VALUES (%s::uuid, %s, %s, 'hr_manager')
                    ON CONFLICT (id) DO UPDATE
                    SET role = 'hr_manager',
                        email = EXCLUDED.email,
                        updated_at = now()
                    """,
                    (existing["id"], existing["full_name"] or hr_full_name, hr_email),
                )
                conn.commit()
                return {"created": False, "user": get_user_by_id(existing["id"])}

            pw_hash = hash_password(hr_password)
            cur.execute(
                """
                INSERT INTO public.users (full_name, email, password_hash, role)
                VALUES (%s, %s, %s, 'hr_manager')
                RETURNING id::text AS id, full_name, email, role, created_at
                """,
                (hr_full_name, hr_email, pw_hash),
            )
            created_user = cur.fetchone()
            cur.execute(
                """
                INSERT INTO public.profiles (id, full_name, email, role)
                VALUES (%s::uuid, %s, %s, 'hr_manager')
                ON CONFLICT (id) DO UPDATE
                SET role = 'hr_manager',
                    email = EXCLUDED.email,
                    updated_at = now()
                """,
                (created_user["id"], hr_full_name, hr_email),
            )
        conn.commit()

    return {"created": True, "user": get_user_by_id(created_user["id"])}


def provision_admin() -> dict:
    """Create the admin user in public.users and public.profiles only if missing."""
    admin_email = os.getenv("ADMIN_EMAIL", "").strip().lower()
    admin_password = os.getenv("ADMIN_PASSWORD", "")
    admin_full_name = os.getenv("ADMIN_FULL_NAME", "System Admin").strip() or "System Admin"

    if not admin_email or not admin_password:
        raise RuntimeError("ADMIN_EMAIL and ADMIN_PASSWORD must be configured in .env.")

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id::text AS id, full_name, email, role, created_at
                FROM public.users
                WHERE lower(email) = lower(%s)
                LIMIT 1
                """,
                (admin_email,),
            )
            existing = cur.fetchone()

            if existing:
                if existing["role"] != "admin":
                    cur.execute(
                        "UPDATE public.users SET role = 'admin' WHERE id = %s::uuid",
                        (existing["id"],),
                    )
                cur.execute(
                    """
                    INSERT INTO public.profiles (id, full_name, email, role)
                    VALUES (%s::uuid, %s, %s, 'admin')
                    ON CONFLICT (id) DO UPDATE
                    SET role = 'admin',
                        email = EXCLUDED.email,
                        updated_at = now()
                    """,
                    (existing["id"], existing["full_name"] or admin_full_name, admin_email),
                )
                conn.commit()
                return {"created": False, "user": get_user_by_id(existing["id"])}

            pw_hash = hash_password(admin_password)
            cur.execute(
                """
                INSERT INTO public.users (full_name, email, password_hash, role)
                VALUES (%s, %s, %s, 'admin')
                RETURNING id::text AS id, full_name, email, role, created_at
                """,
                (admin_full_name, admin_email, pw_hash),
            )
            created_user = cur.fetchone()
        conn.commit()

    return {"created": True, "user": get_user_by_id(created_user["id"])}


if __name__ == "__main__":
    import json
    print(json.dumps(provision_admin(), default=str, indent=2))
