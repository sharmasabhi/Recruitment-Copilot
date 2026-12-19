from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from app.auth import (
    authenticate_user,
    change_user_password,
    create_access_token,
    create_candidate_user,
    get_current_user,
    require_candidate,
    revoke_token,
)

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


@router.get("/candidate/profile")
def candidate_profile(candidate: dict = Depends(require_candidate)):
    return {"user": candidate}


@router.post("/change-password")
def change_password(body: ChangePasswordRequest, current_user: dict = Depends(get_current_user)):
    change_user_password(current_user["id"], body.current_password, body.new_password)
    return {"status": "ok", "message": "Password updated successfully."}
