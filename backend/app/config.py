from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, model_validator
from typing import Literal


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_environment: Literal["development", "test", "staging", "production"] = "production"
    database_url: str = "sqlite:///./trustlens.db"
    secret_key: str = "development-only-change-me"
    access_token_minutes: int = 60
    upload_dir: str = "./uploads"
    max_upload_mb: int = 12
    cors_origins: str = "http://localhost:3000"
    upload_retention_days: int = Field(default=30, ge=7, le=365)
    refresh_token_days: int = 14
    cookie_secure: bool = True
    clamav_host: str | None = None
    clamav_port: int = 3310
    async_search_enabled: bool = False
    celery_broker_url: str = "redis://localhost:6379/0"
    public_image_search_enabled: bool = False
    google_cloud_project: str | None = None

    @model_validator(mode="after")
    def validate_security_settings(self):
        if self.secret_key in {"development-only-change-me", "replace-with-a-long-random-secret"} or len(self.secret_key) < 32:
            raise ValueError("SECRET_KEY must be a unique random value of at least 32 characters")
        if self.app_environment == "production" and not self.cookie_secure:
            raise ValueError("COOKIE_SECURE must be enabled in production")
        return self

settings = Settings()
