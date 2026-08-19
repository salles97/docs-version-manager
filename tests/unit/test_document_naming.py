import pytest

from doc_version_manager.documents.naming import build_git_path


def test_build_git_path_normalizes_codes() -> None:
    assert build_git_path("Pacote 001", "Modelo Geral", "IFC") == (
        "PACOTE-001--MODELO-GERAL.ifc"
    )


def test_build_git_path_rejects_traversal() -> None:
    with pytest.raises(ValueError, match="Código inválido"):
        build_git_path("../secret", "modelo", "ifc")


def test_build_git_path_rejects_invalid_extension() -> None:
    with pytest.raises(ValueError, match="Extensão inválida"):
        build_git_path("pacote", "modelo", "../ifc")
