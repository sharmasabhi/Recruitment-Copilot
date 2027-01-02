from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from app.auth import (
    authenticate_user,
    change_user_password,
    create_access_token,
    create_candidate_user,
    create_password_reset_request,
    get_current_user,
    require_candidate,
    reset_user_password,
    revoke_token,
)
from app.db import get_db_connection
from app.m4_store import log_candidate_activity
from app.routes.admin import _cascade_delete_candidate_in_tx, _cleanup_uploaded_files
from app.routes.matching import remove_cached_report

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=6, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)


class ResetPasswordRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    token: str = Field(..., min_length=1, max_length=256)
    new_password: str = Field(..., min_length=6, max_length=128)


def _redirect_for_role(role: str) -> str:
    if role == "admin":
        return "/admin.html"
    if role == "hr_manager":
        return "/hr.html"
    return "/index.html"


@router.post("/register")
def register(body: RegisterRequest):
    user = create_candidate_user(body.full_name, body.email, body.password)
    token, expires_in = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": user,
        "redirect_to": _redirect_for_role(user["role"]),
    }


@router.post("/login")
def login(body: LoginRequest):
    user = authenticate_user(body.email, body.password)
    token, expires_in = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": user,
        "redirect_to": _redirect_for_role(user["role"]),
    }


@router.post("/logout")
def logout(authorization: str = Header(default="")):
    if authorization.startswith("Bearer "):
        token = authorization[len("Bearer "):].strip()
        if token:
            revoke_token(token)
    return {"status": "ok"}


@router.get("/me")
def me(current_user: dict = Depends(get_current_user)):
    return {
        "user": current_user,
        "redirect_to": _redirect_for_role(current_user["role"]),
    }


@router.delete("/me")
def delete_own_account(
    current_user: dict = Depends(get_current_user),
    authorization: str = Header(default=""),
):
    """Permanently delete the authenticated candidate's own account and cascaded records."""
    user_id = str(current_user.get("id") or "")
    email = (current_user.get("email") or "").strip().lower()
    if current_user.get("role") != "candidate" or email in {"admin@resume.com", "hr@resume.com"}:
        raise HTTPException(status_code=403, detail="Only candidate accounts can be self-deleted here.")

    file_paths: list[str] = []
    full_name = (current_user.get("full_name") or "").strip()
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            file_paths = _cascade_delete_candidate_in_tx(cur, user_id)
            log_candidate_activity(
                cur=cur,
                candidate_id=None,
                candidate_name=full_name,
                candidate_email=email,
                event_type="account_deleted",
                action_label="Deleted",
                description="Deleted account",
            )
        conn.commit()

    _cleanup_uploaded_files(file_paths)
    remove_cached_report(user_id)
    if authorization.startswith("Bearer "):
        token = authorization[len("Bearer "):].strip()
        if token:
            revoke_token(token)
    return {"status": "ok", "message": "Account deleted permanently.", "candidate_id": user_id}


@router.get("/candidate/profile")
def candidate_profile(candidate: dict = Depends(require_candidate)):
    return {"user": candidate}


@router.post("/change-password")
def change_password(body: ChangePasswordRequest, current_user: dict = Depends(get_current_user)):
    change_user_password(current_user["id"], body.current_password, body.new_password)
    return {"status": "ok", "message": "Password updated successfully."}


@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordRequest):
    return create_password_reset_request(body.email)


@router.post("/reset-password")
def reset_password(body: ResetPasswordRequest):
    reset_user_password(body.email, body.token, body.new_password)
    return {"status": "ok", "message": "Password has been reset. You can now sign in with your new password."}
