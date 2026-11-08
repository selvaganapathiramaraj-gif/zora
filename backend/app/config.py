from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg:///zora_dev"
    test_database_url: str = "postgresql+psycopg:///zora_test"
    ollama_url: str = "http://localhost:11434"
    # Changing this re-embeds every chunk; its dimension must match EMBEDDING_DIMENSION.
    embedding_model: str = "nomic-embed-text"
    # Reads client notes into requirements. Never decides plan eligibility.
    llm_model: str = "qwen3:4b"
    # Older data is flagged in every draft that uses it.
    plan_facts_max_age_days: int = 90
    help_pages_max_age_days: int = 30
    # Sign-in. Set COOKIE_SECURE=true once the app is served over HTTPS.
    session_hours: int = 12
    cookie_secure: bool = False
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    # Behind a Cloudflare Tunnel every request arrives from cloudflared on this
    # machine, so the visitor's address is read from CF-Connecting-IP instead.
    # Only trusted when the request really comes from this machine.
    trust_cloudflare_header: bool = False


settings = Settings()
