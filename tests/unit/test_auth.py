from uuid import uuid4

import jwt

from doc_version_manager.auth.service import hash_api_key, issue_user_token
from doc_version_manager.config import Settings


def test_api_key_hash_is_deterministic_and_not_plaintext() -> None:
    digest = hash_api_key("service-secret")

    assert digest == hash_api_key("service-secret")
    assert digest != "service-secret"


def test_user_token_contains_expected_identity() -> None:
    user_id = uuid4()
    secret = "test-secret-that-is-at-least-32-bytes"
    settings = Settings(jwt_secret=secret)

    token = issue_user_token(user_id, "user@example.com", settings)
    payload = jwt.decode(token, secret, algorithms=["HS256"])

    assert payload["sub"] == str(user_id)
    assert payload["email"] == "user@example.com"
    assert payload["kind"] == "USER"
    assert payload["exp"] - payload["iat"] == 3600
