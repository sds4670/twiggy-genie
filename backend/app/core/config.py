import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    env: str = os.getenv("ENV", "dev")
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./twiggy.db")
    jwt_secret: str = os.getenv("JWT_SECRET", "dev-only-secret-change-me-32-bytes-min!")
    jwt_issuer: str = "twiggy"
    jwt_audience: str = "twiggy-api"
    user_token_hours: int = 24 * 7
    eval_token_hours: int = 24 * 30
    # Assumptions, documented in ARCHITECTURE.md
    travel_speed_kmph: float = float(os.getenv("TRAVEL_SPEED_KMPH", "25"))
    enforce_open_hours: bool = os.getenv("ENFORCE_OPEN_HOURS", "false").lower() == "true"
    high_value_threshold_inr: int = 2000
    eval_rate_limit_per_min: int = int(os.getenv("EVAL_RATE_LIMIT", "60"))
    # Simulator: real seconds = simulated minutes * 60 / sim_speed. 1.0 = real-time, higher = faster demos.
    sim_speed: float = float(os.getenv("SIM_SPEED", "1"))
    sim_tick_seconds: float = float(os.getenv("SIM_TICK_SECONDS", "1"))
    # Genie agent
    llm_provider: str = os.getenv("LLM_PROVIDER", "gemini")  # "gemini" or "groq"
    google_api_key: str = os.getenv("GOOGLE_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    # llama-3.3-70b-versatile was retired by Groq (confirmed live: 404 model_not_found,
    # 24 Dec 2026) -- openai/gpt-oss-120b is the verified-working tool-calling
    # replacement, live-tested end-to-end (chat + real tool calls) this session.
    groq_model: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    llm_max_retries: int = int(os.getenv("LLM_MAX_RETRIES", "2"))
    llm_request_timeout_seconds: float = float(os.getenv("LLM_REQUEST_TIMEOUT_SECONDS", "30"))
    agent_mcp_url: str = os.getenv("AGENT_MCP_URL", "http://127.0.0.1:8000/mcp")
    agent_max_tool_calls: int = int(os.getenv("AGENT_MAX_TOOL_CALLS", "6"))
    agent_tool_timeout_seconds: float = float(os.getenv("AGENT_TOOL_TIMEOUT_SECONDS", "15"))


settings = Settings()
if settings.env == "prod" and settings.jwt_secret.startswith("dev-only"):
    raise RuntimeError("JWT_SECRET must be set in prod")
