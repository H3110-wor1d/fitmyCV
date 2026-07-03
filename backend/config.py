from functools import lru_cache
from typing import List

from langchain_openai import AzureChatOpenAI
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "backend/.env"), env_file_encoding="utf-8", extra="ignore")

    # Postgres + Storage only -- this build has no login, so Supabase Auth is
    # never used. A free Supabase project works fine here purely as a hosted
    # Postgres database and object store.
    supabase_url: str = Field(alias="SUPABASE_URL")
    supabase_service_role_key: str = Field(alias="SUPABASE_SERVICE_ROLE_KEY")
    supabase_db_url: str = Field(alias="SUPABASE_DB_URL")

    azure_openai_endpoint: str = Field(alias="AZURE_OPENAI_ENDPOINT")
    azure_openai_api_key: str = Field(alias="AZURE_OPENAI_API_KEY")
    azure_openai_api_version: str = Field(default="2024-02-01", alias="AZURE_OPENAI_API_VERSION")
    azure_openai_main_deployment: str = Field(default="gpt-4o", alias="AZURE_OPENAI_MAIN_DEPLOYMENT")
    azure_openai_mini_deployment: str = Field(default="gpt-4.1-mini", alias="AZURE_OPENAI_MINI_DEPLOYMENT")

    cors_origins: str = Field(default="http://localhost:5173", alias="CORS_ORIGINS")
    generated_signed_url_ttl_seconds: int = Field(default=3600, alias="GENERATED_SIGNED_URL_TTL_SECONDS")

    langsmith_tracing: str = Field(default="false", alias="LANGSMITH_TRACING")
    langsmith_project: str = Field(default="fitmycv-core", alias="LANGSMITH_PROJECT")
    langsmith_api_key: str | None = Field(default=None, alias="LANGSMITH_API_KEY")

    @field_validator("supabase_db_url")
    @classmethod
    def require_direct_postgres_port(cls, value: str) -> str:
        if ":6543" in value:
            raise ValueError("SUPABASE_DB_URL must use the direct Postgres port 5432, not pooler port 6543.")
        return value

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def _azure_client(deployment: str, streaming: bool) -> AzureChatOpenAI:
    settings = get_settings()
    return AzureChatOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        azure_deployment=deployment,
        api_version=settings.azure_openai_api_version,
        api_key=settings.azure_openai_api_key,
        temperature=0.3,
        streaming=streaming,
    )


def get_llm_mini(streaming: bool = True) -> AzureChatOpenAI:
    return _azure_client(get_settings().azure_openai_mini_deployment, streaming)


def get_llm_main(streaming: bool = True) -> AzureChatOpenAI:
    return _azure_client(get_settings().azure_openai_main_deployment, streaming)
