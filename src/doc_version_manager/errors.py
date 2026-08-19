import logging
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


@dataclass
class AppError(Exception):
    status_code: int
    code: str
    message: str


ERRORS_BY_STATUS: dict[int, tuple[str, str]] = {
    401: ("unauthorized", "Não autenticado"),
    403: ("forbidden", "Acesso negado"),
    404: ("not_found", "Recurso não encontrado"),
    409: ("conflict", "Conflito"),
    422: ("validation_error", "Dados inválidos"),
    500: ("internal_error", "Erro interno"),
    502: ("upstream_error", "Falha no serviço externo"),
    503: ("service_unavailable", "Serviço indisponível"),
}


def error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(
        request: Request,
        exc: AppError,
    ) -> JSONResponse:
        return error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        code, message = ERRORS_BY_STATUS[422]
        return error_response(422, code, message)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        default = ("http_error", "Erro HTTP")
        code, message = ERRORS_BY_STATUS.get(exc.status_code, default)
        return error_response(exc.status_code, code, message)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(
        request: Request,
        exc: Exception,
    ) -> JSONResponse:
        logger.exception("Unhandled error")
        code, message = ERRORS_BY_STATUS[500]
        return error_response(500, code, message)
