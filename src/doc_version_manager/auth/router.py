from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pwdlib import PasswordHash
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from doc_version_manager.auth.dependencies import get_current_identity
from doc_version_manager.auth.models import User
from doc_version_manager.auth.schemas import Identity
from doc_version_manager.auth.service import issue_user_token
from doc_version_manager.condominiums.models import PrincipalType
from doc_version_manager.config import Settings, get_settings
from doc_version_manager.database import get_session
from doc_version_manager.errors import AppError

router = APIRouter(prefix="/auth", tags=["auth"])
password_hash = PasswordHash.recommended()
DUMMY_PASSWORD_HASH = (
    "$argon2id$v=19$m=65536,t=3,p=4$batOmHfBGzZzL1XjqFUc7Q"
    "$g/HyZA2cto6z+TyVAUA13yl0pSQfSYWAwW5iuOxeyaU"
)


class LoginRequest(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    expires_in: int


class CreateUserRequest(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    is_admin: bool


@router.post("/token", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> TokenResponse:
    user = await session.scalar(select(User).where(User.email == body.email))
    encoded_password = (
        user.password_hash
        if user is not None and user.status == "ACTIVE"
        else DUMMY_PASSWORD_HASH
    )
    password_is_valid = _password_matches(body.password, encoded_password)
    if (
        user is None
        or user.status != "ACTIVE"
        or not password_is_valid
    ):
        raise AppError(401, "invalid_credentials", "Credenciais inválidas")
    return TokenResponse(
        access_token=issue_user_token(user.id, user.email, settings),
        token_type="bearer",
        expires_in=3600,
    )


@router.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_user(
    body: CreateUserRequest,
    identity: Annotated[Identity, Depends(get_current_identity)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    if identity.kind is not PrincipalType.USER:
        raise AppError(403, "forbidden", "Acesso negado")
    admin = await session.scalar(select(User).where(User.id == identity.id))
    if admin is None or admin.status != "ACTIVE" or not admin.is_admin:
        raise AppError(403, "forbidden", "Acesso negado")
    if await session.scalar(select(User.id).where(User.email == body.email)):
        raise AppError(409, "conflict", "Usuário já existe")

    user = User(
        email=body.email,
        password_hash=password_hash.hash(body.password),
        is_admin=False,
        status="ACTIVE",
        created_at=datetime.now(UTC),
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AppError(409, "conflict", "Usuário já existe") from None
    await session.refresh(user)
    return user


def _password_matches(password: str, encoded: str) -> bool:
    return password_hash.verify(password, encoded)
