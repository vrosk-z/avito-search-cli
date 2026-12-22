from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_settings_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in (
        "AVITO_PROXY",
        "AVITO_PROFILE_DIR",
        "AVITO_HEADLESS",
        "AVITO_PAGES",
        "AVITO_PAGES_FROM",
        "AVITO_TIMEOUT_S",
        "AVITO_SELECTOR_TIMEOUT_S",
        "AVITO_CHALLENGE_TIMEOUT_S",
        "AVITO_DELAY_S",
        "AVITO_RETRIES",
        "AVITO_RETRY_BACKOFF_S",
        "AVITO_RETRY_BACKOFF_FACTOR",
        "AVITO_RETRY_MAX_BACKOFF_S",
        "AVITO_RETRY_JITTER",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
