import pytest

from doc_version_manager.auth.api_key import require_api_key
from doc_version_manager.config import Settings
from doc_version_manager.errors import AppError


def test_require_api_key_accepts_matching_secret() -> None:
    require_api_key("secret-key", Settings(api_key="secret-key"))


@pytest.mark.parametrize("provided", [None, "", "wrong"])
def test_require_api_key_rejects_missing_or_wrong(provided: str | None) -> None:
    with pytest.raises(AppError) as exc:
        require_api_key(provided, Settings(api_key="secret-key"))
    assert exc.value.status_code == 401


def test_require_api_key_rejects_non_ascii_without_type_error() -> None:
    with pytest.raises(AppError) as exc:
        require_api_key("chave-não-ascii", Settings(api_key="secret-key"))
    assert exc.value.status_code == 401
