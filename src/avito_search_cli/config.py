"""Configuration loaded from CLI overrides, environment variables and .env."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote, quote_plus, unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROXY_SCHEMES = frozenset({"http", "https", "socks5"})


class ProxyConfig(BaseModel):
    """Validated proxy URL in Playwright's proxy dictionary form."""

    model_config = ConfigDict(frozen=True)

    server: str
    username: str | None = None
    password: SecretStr | None = None

    @classmethod
    def parse(cls, url: str) -> ProxyConfig:
        raw = url.strip()
        if not raw:
            raise ValueError("proxy URL is empty")
        parsed = urlsplit(raw)
        scheme = parsed.scheme.lower()
        if scheme not in PROXY_SCHEMES:
            raise ValueError("proxy URL scheme must be http, https or socks5")
        host = parsed.hostname
        if not host:
            raise ValueError("proxy URL must include a host")
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("proxy URL has an invalid port") from exc
        if port is None:
            raise ValueError("proxy URL must include a port")
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ValueError("proxy URL must not contain a path, query or fragment")
        if parsed.password is not None and not parsed.username:
            raise ValueError("proxy URL has a password without a username")
        host_part = f"[{host}]" if ":" in host else host
        return cls(
            server=f"{scheme}://{host_part}:{port}",
            username=unquote(parsed.username) if parsed.username else None,
            password=(SecretStr(unquote(parsed.password)) if parsed.password is not None else None),
        )

    def as_playwright(self) -> dict[str, str]:
        data = {"server": self.server}
        if self.username:
            data["username"] = self.username
        if self.password is not None:
            data["password"] = self.password.get_secret_value()
        return data

    def redact(self, text: str) -> str:
        """Replace proxy credentials and their URL-encoded forms in text."""
        secrets: list[str] = []
        if self.username:
            secrets.extend(
                (self.username, quote(self.username, safe=""), quote_plus(self.username))
            )
        if self.password is not None:
            password = self.password.get_secret_value()
            if password:
                secrets.extend((password, quote(password, safe=""), quote_plus(password)))
        for secret in sorted(set(secrets), key=len, reverse=True):
            text = text.replace(secret, "***")
        return text


class Settings(BaseSettings):
    """Runtime settings; CLI flags override environment values."""

    model_config = SettingsConfigDict(
        env_prefix="AVITO_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        allow_inf_nan=False,
    )

    proxy: ProxyConfig | None = None
    profile_dir: Path | None = None
    headless: bool = True
    pages: int = Field(default=1, ge=1, le=100)
    pages_from: int | None = Field(default=None, ge=1, le=100)
    limit: int | None = Field(default=None, ge=1)
    timeout_s: float = Field(default=60.0, gt=0)
    selector_timeout_s: float = Field(default=15.0, gt=0)
    challenge_timeout_s: float = Field(default=60.0, gt=0)
    delay_s: float = Field(default=3.0, ge=0)
    retries: int = Field(default=2, ge=0)
    retry_backoff_s: float = Field(default=1.0, ge=0)
    retry_backoff_factor: float = Field(default=2.0, ge=1)
    retry_max_backoff_s: float = Field(default=30.0, ge=0)
    retry_jitter: float = Field(default=0.25, ge=0, le=1)

    @field_validator("proxy", mode="before")
    @classmethod
    def _parse_proxy(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return ProxyConfig.parse(stripped) if stripped else None
        return value

    @field_validator("profile_dir", mode="before")
    @classmethod
    def _parse_profile_dir(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return Path(stripped).expanduser() if stripped else None
        if isinstance(value, Path):
            return value.expanduser()
        return value
