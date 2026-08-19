import re

SAFE_PACKAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,99}$")
SAFE_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_package_code(value: str) -> str:
    if not SAFE_PACKAGE.fullmatch(value):
        raise ValueError("Código de pacote inválido")
    return re.sub(r"[ _]+", "-", value.strip()).upper()


def validate_filename(value: str) -> str:
    name = value.strip()
    if "/" in name or "\\" in name or not SAFE_FILENAME.fullmatch(name):
        raise ValueError("Nome de arquivo inválido")
    if "." not in name or name.startswith("."):
        raise ValueError("Nome de arquivo inválido")
    return name


def build_git_path(package_code: str, filename: str) -> str:
    return f"{normalize_package_code(package_code)}/{validate_filename(filename)}"


def tag_prefix(package_code: str, filename: str) -> str:
    return f"{build_git_path(package_code, filename)}/"


def build_tag_name(package_code: str, filename: str, version: int) -> str:
    if version < 1:
        raise ValueError("Versão inválida")
    return f"{build_git_path(package_code, filename)}/v{version}"


def parse_version_number(tag_name: str) -> int | None:
    suffix = tag_name.rsplit("/", 1)[-1]
    if suffix.startswith("v") and suffix[1:].isdigit():
        return int(suffix[1:])
    return None


def next_version_number(tag_names: list[str]) -> int:
    numbers = [
        parsed
        for name in tag_names
        if (parsed := parse_version_number(name)) is not None
    ]
    return max(numbers, default=0) + 1


def validate_author(name: str, email: str) -> tuple[str, str]:
    cleaned_name = name.strip()
    cleaned_email = email.strip()
    if not cleaned_name or len(cleaned_name) > 100:
        raise ValueError("Autor inválido")
    if not EMAIL.fullmatch(cleaned_email):
        raise ValueError("Autor inválido")
    return cleaned_name, cleaned_email
