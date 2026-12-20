"""
Test session setup:
- Qt runs offscreen (no display needed, no windows popping up), set before any QApplication is created.
- Generated resources (frangilive/resources/devices.json and icons, git-ignored) are generated if missing,
  so a fresh clone can run the suite. Most tests use tests/device_fixtures.py instead of devices.json.
- An app event subscriber that fails (logged, not raised, by frangilive.events) fails the test.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

_ROOT = Path(__file__).resolve().parents[1]
_RESOURCES = _ROOT / "frangilive" / "resources"


def _run_script(module: str) -> None:
    subprocess.run([sys.executable, "-m", module], cwd=_ROOT, env=os.environ.copy(), check=True,
                   stdout=subprocess.DEVNULL)


def _missing_icons() -> list[str]:
    devices = json.loads((_RESOURCES / "devices.json").read_text(encoding="utf-8"))
    return [name for name in (i.get("icon_name") for i in devices.get("devices", devices.get("audio_instruments", [])))
            if name and not (_RESOURCES / "icons" / name).exists()]


def pytest_configure(config):
    if not (_RESOURCES / "devices.json").exists():
        _run_script("scripts.make_device_library")
    if _missing_icons():
        _run_script("scripts.generate_icons")


@pytest.fixture(autouse=True)
def _fail_on_subscriber_errors(caplog):
    """frangilive.events logs a failing subscriber and carries on (a show must go on): in tests, it fails."""
    yield
    failures = [record.getMessage() for record in caplog.records if record.name == "frangilive.events"]
    assert not failures, f"An app event subscriber failed: {failures}"
