"""Configuration has no network side effects and never prints credentials."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse


DEFAULT_MODEL = "GigaChat-3-Pro"
DEFAULT_BASE_URL = "https://api.giga.chat/v1"


def load_env(path: str = ".env") -> None:
    """Read simple KEY=VALUE lines without executing shell expressions."""
    source = Path(path)
    if not source.is_file():
        return
    for line in source.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if separator and key.strip().replace("_", "").isalnum():
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


@dataclass(frozen=True)
class Settings:
    credentials: str = field(default="", repr=False)
    scope: str = "GIGACHAT_API_PERS"
    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    auth_url: str = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
    ca_bundle: str | None = None
    timeout: float = 25
    db_path: str = "data/tutor.sqlite3"
    host: str = "127.0.0.1"
    port: int = 8000
    secure_cookie: bool = False
    allow_wildcard_bind: bool = False

    def __post_init__(self) -> None:
        for url in (self.base_url, self.auth_url):
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.netloc or parsed.username:
                raise ValueError("GigaChat URLs must use HTTPS without embedded credentials")
        if not 1 <= self.timeout <= 120:
            raise ValueError("GIGACHAT_TIMEOUT must be between 1 and 120 seconds")
        if self.host not in {"127.0.0.1", "localhost"} and not (
            self.host == "0.0.0.0" and self.allow_wildcard_bind
        ):
            raise ValueError("Wildcard binding requires TUTOR_ALLOW_WILDCARD_BIND=1")

    @classmethod
    def from_env(cls) -> "Settings":
        load_env()
        base_url = os.getenv("GIGACHAT_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
        model = os.getenv("GIGACHAT_MODEL", DEFAULT_MODEL)
        if base_url == DEFAULT_BASE_URL and model == "GigaChat":
            # Migrate .env files copied from the original example.
            model = DEFAULT_MODEL
        return cls(
            credentials=os.getenv("GIGACHAT_CREDENTIALS", "").strip(),
            scope=os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"),
            model=model,
            base_url=base_url,
            auth_url=os.getenv("GIGACHAT_AUTH_URL", "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"),
            ca_bundle=os.getenv("GIGACHAT_CA_BUNDLE") or None,
            timeout=float(os.getenv("GIGACHAT_TIMEOUT", "25")),
            db_path=os.getenv("TUTOR_DB", "data/tutor.sqlite3"),
            host=os.getenv("TUTOR_HOST", "127.0.0.1"),
            port=int(os.getenv("TUTOR_PORT", "8000")),
            secure_cookie=os.getenv("TUTOR_SECURE_COOKIE", "0") == "1",
            allow_wildcard_bind=os.getenv("TUTOR_ALLOW_WILDCARD_BIND", "0") == "1",
        )

