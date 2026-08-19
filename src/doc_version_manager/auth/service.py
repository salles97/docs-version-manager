import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

from doc_version_manager.config import Settings


def hash_api_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


def issue_user_token(user_id: UUID, email: str, settings: Settings) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user_id),
            "email": email,
            "kind": "USER",
            "iat": now,
            "exp": now + timedelta(hours=1),
        },
        settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
