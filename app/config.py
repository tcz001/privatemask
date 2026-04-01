from dataclasses import dataclass
import os
from pathlib import Path


def _load_env_files() -> None:
    for env_name in (".env", ".env.local-model"):
        env_path = Path.cwd() / env_name
        if not env_path.exists():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            os.environ.setdefault(key, value)


_load_env_files()


@dataclass(frozen=True)
class Settings:
    host: str = os.getenv("MASKING_HOST", "0.0.0.0")
    port: int = int(os.getenv("MASKING_PORT", "8080"))
    enable_model: bool = os.getenv("MASKING_ENABLE_MODEL", "false").lower() == "true"
    model_backend: str = os.getenv("MASKING_MODEL_BACKEND", "mock")
    model_path: str = os.getenv("MASKING_MODEL_PATH", "")
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_base_url: str = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    openai_model: str = os.getenv("MASKING_OPENAI_MODEL", "")
    openai_timeout_seconds: int = int(os.getenv("MASKING_OPENAI_TIMEOUT_SECONDS", "30"))
    request_max_chars: int = int(os.getenv("MASKING_REQUEST_MAX_CHARS", "20000"))


SETTINGS = Settings()
