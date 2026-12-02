from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Sawich Farm Supply and Tender Management API"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://sawich:sawich@localhost:5432/sawich"
    secret_key: str = "dev-only-change-me"
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    reset_token_minutes: int = 30
    cors_origins: str = "http://localhost:5173"
    product_cache_seconds: int = 60
    enable_scheduler: bool = True
    slow_query_ms: int = 300
    seed_admin_email: str = "admin@sawichfarm.co.ke"
    seed_admin_password: str = "ChangeMe123!"

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        # Render and Heroku style URLs
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url[len("postgres://"):]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        return url

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def validate_for_runtime(self) -> None:
        if self.environment == "production" and self.secret_key.startswith("dev-only"):
            raise RuntimeError("SECRET_KEY must be set to a strong secret in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
