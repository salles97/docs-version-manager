from functools import lru_cache

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_github_private_key(value: object) -> str:
    if isinstance(value, SecretStr):
        raw = value.get_secret_value()
    elif value is None:
        raw = ""
    else:
        raw = str(value)
    normalized = raw.strip().strip('"').strip("'")
    if "\\n" in normalized:
        normalized = normalized.replace("\\n", "\n")
    return normalized


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    api_key: SecretStr = SecretStr("")
    github_repository: str = ""
    github_api_url: str = "https://api.github.com"
    github_org: str = ""
    github_app_id: str = ""
    github_installation_id: str = ""
    github_private_key: SecretStr = SecretStr("")
    max_upload_bytes: int = 10 * 1024 * 1024
    allowed_extensions: str = "ifc,json,pdf,txt,doc,docx,xls,xlsx"

    @field_validator("github_private_key", mode="before")
    @classmethod
    def normalize_private_key(cls, value: object) -> SecretStr:
        return SecretStr(normalize_github_private_key(value))


@lru_cache
def get_settings() -> Settings:
    return Settings()
