from __future__ import annotations

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from tools.release_checklist import APK, has_binary_claim, inspect


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    (tmp_path / "config").mkdir()
    for name in (
        "android-device-validation",
        "release-blocker-inventory",
        "runtime-artifacts",
        "windows-release",
    ):
        shutil.copy(ROOT / "config" / f"{name}.seed.json", tmp_path / "config")
    (tmp_path / "tools").mkdir()
    shutil.copy(ROOT / "tools/release_checklist.py", tmp_path / "tools")
    return tmp_path


def run(repo: Path, *args: str) -> tuple[int, dict]:
    result = subprocess.run(
        [sys.executable, str(repo / "tools/release_checklist.py"), "--json", *args],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    return result.returncode, json.loads(result.stdout)


def test_missing_outputs_do_not_block_sources_or_claim_builds(repo: Path) -> None:
    rc, report = run(repo)
    assert rc == 0
    assert report["source_only"] is True
    assert report["binary_release_allowed"] is False
    for platform in ("android", "windows"):
        assert report["platforms"][platform]["output_status"] == "missing"
        assert report["platforms"][platform]["release_blockers"]
    rc, report = run(repo, "--require-output", "windows", "--require-output", "android")
    assert rc == 1
    assert len(report["errors"]) == 2
    assert not (repo / "apps").exists()


def test_incomplete_or_wrong_outputs_never_pass_layout_check(repo: Path) -> None:
    apk = repo / APK
    apk.parent.mkdir(parents=True)
    apk.write_bytes(b"not a ZIP")
    config = json.loads((repo / "config/windows-release.seed.json").read_text())
    bundle = repo / config["bundle_root"]
    bundle.mkdir(parents=True)
    (bundle / config["binary_name"]).write_bytes(b"not a PE")
    (bundle / "flutter_windows.dll").touch()
    report = inspect(repo, require=("android", "windows"))
    assert len(report["errors"]) == 2
    assert report["platforms"]["android"]["output_status"] == "incomplete"
    windows = report["platforms"]["windows"]
    assert windows["output_status"] == "incomplete"
    assert "flutter_windows.dll" in windows["missing_or_invalid"]
    assert any("invalid PE header" in name for name in windows["missing_or_invalid"])
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("AndroidManifest.xml", b"fixture")
        archive.writestr("classes.dex", b"fixture")
        archive.writestr("lib/one/libapp.so", b"fixture")
        archive.writestr("lib/two/libflutter.so", b"fixture")
    assert inspect(repo, require=("android",))["errors"]


def test_layout_presence_cannot_approve_or_publish_binaries(repo: Path) -> None:
    apk = repo / APK
    apk.parent.mkdir(parents=True)
    with zipfile.ZipFile(apk, "w") as archive:
        for entry in (
            "AndroidManifest.xml", "classes.dex", "lib/test/libapp.so", "lib/test/libflutter.so"
        ):
            archive.writestr(entry, b"fixture")
    config = json.loads((repo / "config/windows-release.seed.json").read_text())
    for name in config["required_files"]:
        path = repo / config["bundle_root"] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    runner = repo / config["bundle_root"] / config["binary_name"]
    runner.write_bytes(b"MZ".ljust(60, b"\0") + (64).to_bytes(4, "little") + b"PE\0\0")
    rc, report = run(repo, "--require-output", "android", "--require-output", "windows")
    assert rc == 0
    assert report["binary_release_allowed"] is False
    assert all(
        state["output_status"] == "layout_found" and state["release_blockers"]
        for state in report["platforms"].values()
    )


def test_policy_drift_fails_closed(repo: Path) -> None:
    path = repo / "config/release-blocker-inventory.seed.json"
    seed = json.loads(path.read_text())
    seed["ships_apk"] = True
    path.write_text(json.dumps(seed))
    rc, report = run(repo)
    assert rc == 1
    assert report["binary_release_allowed"] is False
    assert report["errors"]


@pytest.mark.parametrize(
    "claim",
    [
        "Download client%2EApK", "AAB included", "New .msix installer",
        "Official binaries available.", "Now on Microsoft Store",
    ],
)
def test_extra_claim_does_not_cancel_out_against_footer(claim: str) -> None:
    assert has_binary_claim(f"No APK or EXE binaries.\n{claim}")
