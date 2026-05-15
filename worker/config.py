from pydantic_settings import BaseSettings
from functools import lru_cache

class WorkerSettings(BaseSettings):
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/alert_triage"
    openai_api_key: str = ""
    llm_model: str = "gpt-4o"
    gitlab_url: str = "https://gitlab.com"
    gitlab_token: str = ""
    gitlab_project_id: str = ""
    poll_interval_seconds: float = 2.0
    max_retries: int = 3
    kill_switch: bool = False
    require_approval_first_run: bool = True
    secret_key: str = "change-me"
    debug: bool = False

    class Config:
        env_file = ".env"

@lru_cache()
def get_settings() -> WorkerSettings:
    return WorkerSettings()
