from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_settings_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in (
        "AVITO_PROXY",
        "AVITO_PAGES",
        "AVITO_TIMEOUT_S",
        "AVITO_SELECTOR_TIMEOUT_S",
        "AVITO_CHALLENGE_TIMEOUT_S",
        "AVITO_DELAY_S",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
