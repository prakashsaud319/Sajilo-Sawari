from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    app_secret: str = "local-development-key-change-me-1234567890"
    database_url: str = "sqlite:///./sajilo-sawari.db"
    admin_phone: str = ""
    public_base_url: str = "http://127.0.0.1:8000"
    allowed_hosts: str = "localhost,127.0.0.1,testserver"
    trusted_proxy_ips: str = ""
    sms_provider: str = "development"
    twilio_verify_service_sid: str = ""
    twilio_api_key: str = ""
    twilio_api_secret: str = ""
    khalti_secret_key: str = ""
    khalti_mode: str = "sandbox"
    esewa_secret_key: str = ""
    esewa_product_code: str = ""
    esewa_mode: str = "sandbox"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def settings() -> Settings:
    return Settings()
