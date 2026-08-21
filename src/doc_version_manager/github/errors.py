from doc_version_manager.errors import AppError


class GitHubConfigurationError(AppError):
    def __init__(self) -> None:
        super().__init__(
            502,
            "github_configuration_error",
            "GitHub configuration failed",
        )


class GitHubNotFoundError(AppError):
    def __init__(self) -> None:
        super().__init__(
            404,
            "github_not_found",
            "Resource not found on GitHub",
        )


class GitHubConflictError(AppError):
    def __init__(self) -> None:
        super().__init__(
            409,
            "github_conflict",
            "Conflict updating GitHub",
        )


class GitHubUncertainError(AppError):
    def __init__(self) -> None:
        super().__init__(
            503,
            "github_result_unknown",
            "GitHub operation result is uncertain",
        )


class GitHubRequestRejectedError(AppError):
    def __init__(self) -> None:
        super().__init__(
            502,
            "github_request_rejected",
            "GitHub rejected the operation",
        )
