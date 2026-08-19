from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://doc:doc@localhost:5432/doc"
    jwt_secret: SecretStr = SecretStr("development-only-change-me")
    github_api_url: str = "https://api.github.com"
    github_org: str = ""
    github_app_id: str = ""
    github_installation_id: str = ""
    github_private_key: SecretStr = SecretStr("")
    max_upload_bytes: int = 10 * 1024 * 1024
    allowed_extensions: str = "ifc,json,pdf,txt"


@lru_cache
def get_settings() -> Settings:
    return Settings()
