from pydantic_settings import BaseSettings
from functools import lru_cache

class Settings(BaseSettings):
    # App
    app_name: str = "AI Alert Triage Platform"
    debug: bool = False

    # Database
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/alert_triage"

    # LLM (OpenAI)
    openai_api_key: str = ""
    llm_model: str = "gpt-4o"

    # GitLab
    gitlab_url: str = "https://gitlab.com"
    gitlab_token: str = ""
    gitlab_project_id: str = ""

    # GitHub OAuth (profile-only)
    github_client_id: str = ""
    github_client_secret: str = ""
    frontend_url: str = "http://localhost:3000"

    # Operator library — separate GitLab project for operator contribution requests
    gitlab_operator_library_project_id: str = ""

    # Security
    secret_key: str = "change-me-in-production"

    # Airflow (Kind cluster)
    airflow_url: str = "http://host.docker.internal:30007"
    airflow_username: str = "admin"
    airflow_password: str = "admin"

    # S3 — YAML plan storage (alert_executor reads from here)
    s3_bucket: str = "alert-resolutions"
    s3_endpoint_url: str = ""          # leave empty for AWS; set for MinIO/localstack
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_region: str = "us-east-1"

    # Guardrails
    max_retries: int = 3
    kill_switch: bool = False
    require_approval_first_run: bool = True

    class Config:
        env_file = ".env"

@lru_cache()
def get_settings() -> Settings:
    return Settings()
