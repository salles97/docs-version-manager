import re

SAFE_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,99}$")


def validate_code(value: str) -> None:
    if not SAFE_CODE.fullmatch(value):
        raise ValueError("Código inválido")


def _normalize_code(value: str) -> str:
    validate_code(value)
    return re.sub(r"[ _]+", "-", value.strip()).upper()


def build_git_path(
    package_code: str,
    document_code: str,
    extension: str,
) -> str:
    normalized_extension = extension.lower().lstrip(".")
    if not re.fullmatch(r"[a-z0-9]{1,20}", normalized_extension):
        raise ValueError("Extensão inválida")
    return (
        f"{_normalize_code(package_code)}--"
        f"{_normalize_code(document_code)}.{normalized_extension}"
    )
