from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    app_secret: str = "local-development-key-change-me-1234567890"
    database_url: str = "sqlite:///./sajilo-sawari.db"
    admin_phone: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def settings() -> Settings:
    return Settings()
