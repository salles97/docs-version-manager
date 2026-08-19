from doc_version_manager.errors import AppError


class GitHubConfigurationError(AppError):
    def __init__(self) -> None:
        super().__init__(
            502,
            "github_configuration_error",
            "Falha de configuração do GitHub",
        )


class GitHubNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(
            404,
            "github_not_found",
            "Recurso não encontrado no GitHub",
        )


class GitHubConflictError(AppError):
    def __init__(self) -> None:
        super().__init__(
            409,
            "github_conflict",
            "Conflito ao atualizar o GitHub",
        )


class GitHubUncertainError(AppError):
    def __init__(self) -> None:
        super().__init__(
            503,
            "github_result_unknown",
            "Resultado da operação no GitHub é incerto",
        )


class GitHubRequestRejectedError(AppError):
    def __init__(self) -> None:
        super().__init__(
            502,
            "github_request_rejected",
            "GitHub rejeitou a operação",
        )
