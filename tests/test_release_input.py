from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("tz", ["UTC", "America/New_York", "Europe/Moscow"])
def test_release_timestamps_keep_original_iso_and_offset(tmp_path: Path, tz: str) -> None:
    source = tmp_path / "release input.json"
    evidence = {
        "generated_at": "2026-12-14T03:41:05.017760Z",
        "checked_at": "2026-12-14T06:41:05.0177600+03:00",
        "checks": [{"ok": False, "name": "readonly"}],
    }
    original = json.dumps(evidence).encode()
    source.write_bytes(original)
    result = subprocess.run(
        [
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
            "$ErrorActionPreference = 'Stop'; . ./scripts/release-input.ps1; "
            "Read-ReleaseInputJson -Path $env:CHECK_INPUT | ConvertTo-Json -Depth 4 -Compress",
        ],
        cwd=ROOT,
        env={**os.environ, "TZ": tz, "CHECK_INPUT": str(source)},
        capture_output=True,
        check=True,
    )
    assert json.loads(result.stdout) == evidence
    assert source.read_bytes() == original
