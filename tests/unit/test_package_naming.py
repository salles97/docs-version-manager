import pytest

from doc_version_manager.packages.naming import (
    build_git_path,
    build_tag_name,
    next_version_number,
    normalize_package_code,
    parse_version_number,
    tag_prefix,
    validate_author,
    validate_filename,
)


def test_normalize_package_code_uppercases_and_hyphenates() -> None:
    assert normalize_package_code("pac 001") == "PAC-001"


def test_normalize_package_code_rejects_traversal() -> None:
    with pytest.raises(ValueError, match="Código de pacote inválido"):
        normalize_package_code("../secret")


def test_validate_filename_keeps_name_and_extension() -> None:
    assert validate_filename("modelo.ifc") == "modelo.ifc"


def test_validate_filename_rejects_path_separator() -> None:
    with pytest.raises(ValueError, match="Nome de arquivo inválido"):
        validate_filename("a/b.ifc")


def test_build_git_path_and_tag() -> None:
    assert build_git_path("pac-001", "modelo.ifc") == "PAC-001/modelo.ifc"
    assert build_tag_name("pac-001", "modelo.ifc", 3) == "PAC-001/modelo.ifc/v3"
    assert tag_prefix("pac-001", "modelo.ifc") == "PAC-001/modelo.ifc/"


def test_next_version_number_starts_at_one() -> None:
    assert next_version_number([]) == 1
    assert next_version_number(["PAC-001/modelo.ifc/v1", "PAC-001/modelo.ifc/v3"]) == 4
    assert parse_version_number("PAC-001/modelo.ifc/v3") == 3
    assert parse_version_number("PAC-001/modelo.ifc/latest") is None


def test_validate_author_requires_email_shape() -> None:
    assert validate_author("Ada", "ada@example.com") == ("Ada", "ada@example.com")
    with pytest.raises(ValueError, match="Autor inválido"):
        validate_author("Ada", "not-an-email")
