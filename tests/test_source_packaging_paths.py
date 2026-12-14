"""Exercise source-only packaging gates against disposable Git repositories."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SEED = Path("config/windows-bundle-verifier.seed.json")
SUMMARY = Path("build/windows-bundle-verifier/windows-bundle-verifier.json")
WINDOWS_FILE = "apps/windows_shell/windows/runner/Сборка 1.DLL"
ANDROID_FILE = "apps/android_shell/android/app/libs/libcore.aar"


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=CI", "-c", "user.email=ci@example.invalid", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def run(root: Path, script: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(root / "scripts" / script), *args,
        ],
        cwd=root,
        env={**os.environ, "GIT_CEILING_DIRECTORIES": str(root.parent)},
        capture_output=True,
    )


def add_file(root: Path, path: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("test fixture\n", encoding="utf-8")


@pytest.fixture()
def snapshot(tmp_path: Path) -> Path:
    root = tmp_path / "source tree"
    shutil.copytree(ROOT / "scripts", root / "scripts")
    (root / "config").mkdir()
    shutil.copyfile(ROOT / SEED, root / SEED)
    for path in json.loads((root / SEED).read_text(encoding="utf-8"))["required_paths"]:
        add_file(root, path)
    return root


@pytest.fixture()
def repo(snapshot: Path) -> Path:
    git(snapshot, "init", "-q")
    git(snapshot, "config", "core.quotePath", "true")
    git(snapshot, "add", ".")
    git(snapshot, "commit", "--no-gpg-sign", "-qm", "Fixture")
    return snapshot


@pytest.mark.parametrize(
    "path",
    [
        ANDROID_FILE,
        WINDOWS_FILE,
        "apps/android_shell/android/local.properties",
        "apps/android_shell/android/app/src/main/jniLibs/arm64-v8a/libclient.so",
    ],
)
def test_archive_refuses_native_artifacts_even_in_a_non_head_ref(
    repo: Path, tmp_path: Path, path: str
) -> None:
    add_file(repo, path)
    git(repo, "add", "-f", path)
    git(repo, "commit", "--no-gpg-sign", "-qm", "Native artifact")
    git(repo, "rm", "-q", "--", path)
    git(repo, "commit", "--no-gpg-sign", "-qm", "Clean tip")
    out = tmp_path / "proof"
    result = run(
        repo, "prepare-source-release.ps1", "-Tag", "v9.9.9-source",
        "-Ref", "HEAD~1", "-OutDir", str(out),
    )

    assert result.returncode != 0, result.stdout
    assert b"Forbidden source-release file:" in result.stdout
    assert not list(out.glob("*"))


def test_clean_clone_refuses_android_library(repo: Path, tmp_path: Path) -> None:
    add_file(repo, ANDROID_FILE)
    git(repo, "add", "-f", ANDROID_FILE)
    git(repo, "commit", "--no-gpg-sign", "-qm", "Bundled library")
    result = run(
        repo, "verify-clean-clone.ps1", "-Source", str(repo),
        "-WorkRoot", str(tmp_path / "clone"), "-SkipFlutterTests",
    )

    assert result.returncode != 0
    assert b"Forbidden tracked file: " + ANDROID_FILE.encode() in result.stdout


def test_windows_verifier_requires_git(snapshot: Path) -> None:
    result = run(snapshot, "verify-windows-bundle.ps1")
    assert result.returncode != 0
    summary = json.loads((snapshot / SUMMARY).read_text(encoding="utf-8-sig"))
    assert not summary["windows_bundle_ok"]
    assert any("git" in error.lower() for error in summary["errors"])


def test_windows_verifier_requires_tracked_sources(repo: Path) -> None:
    path = "apps/windows_shell/lib/main.dart"
    git(repo, "rm", "-q", "--cached", path)
    assert (repo / path).is_file()
    result = run(repo, "verify-windows-bundle.ps1")

    assert result.returncode != 0
    summary = json.loads((repo / SUMMARY).read_text(encoding="utf-8-sig"))
    assert path in summary["missing_required_paths"]


def test_windows_verifier_distinguishes_local_and_tracked_files(repo: Path) -> None:
    add_file(repo, WINDOWS_FILE)
    result = run(repo, "verify-windows-bundle.ps1")
    assert result.returncode == 0, result.stderr

    git(repo, "add", "-f", WINDOWS_FILE)
    result = run(repo, "verify-windows-bundle.ps1")
    assert result.returncode != 0
    summary = json.loads((repo / SUMMARY).read_text(encoding="utf-8-sig"))
    assert not summary["windows_bundle_ok"]
    assert summary["forbidden_artifacts"] == [WINDOWS_FILE]


def test_source_archive_keeps_unicode_source_names(repo: Path, tmp_path: Path) -> None:
    name = "apps/windows_shell/windows/runner/Сборка 1.cpp"
    add_file(repo, name)
    git(repo, "add", name)
    git(repo, "commit", "--no-gpg-sign", "-qm", "Unicode source file")
    out = tmp_path / "proof"
    result = run(
        repo, "prepare-source-release.ps1", "-Tag", "v9.9.9-source",
        "-OutDir", str(out),
    )

    assert result.returncode == 0, result.stderr
    with zipfile.ZipFile(out / "v9.9.9-source-source.zip") as archive:
        assert archive.read(name).strip() == b"test fixture"


def test_local_native_paths_are_ignored_by_default() -> None:
    paths = [
        ANDROID_FILE,
        "apps/android_shell/android/local.properties",
        "apps/android_shell/android/app/src/main/jniLibs/arm64-v8a/libclient.so",
        "apps/windows_shell/windows/runner/resources/runtime/libcore.dll",
    ]
    assert git(ROOT, "check-ignore", "--no-index", *paths).splitlines() == paths


def test_clean_clone_resolves_relative_work_root_before_changing_location(repo: Path) -> None:
    shutil.copytree(
        ROOT / "tools/source_import",
        repo / "tools/source_import",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (repo / "tests").mkdir()
    shutil.copyfile(ROOT / "tests/test_source_import.py", repo / "tests/test_source_import.py")
    git(repo, "add", "tools", "tests")
    git(repo, "commit", "--no-gpg-sign", "-qm", "Include the import checker")
    relative = "../scratch area"

    result = run(
        repo, "verify-clean-clone.ps1", "-Source", ".", "-WorkRoot", relative,
        "-SkipFlutterTests",
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    work = (repo / relative).resolve()
    proof = json.loads((work / "safe-import-manifest.json").read_text(encoding="utf-8"))
    assert Path(proof["source"]) == work / "repo"
    assert Path(proof["staging"]) == work / "safe-import-stage"
    assert proof["summary"]["included"] > 0
    assert proof["summary"]["blocked"] == 0
    assert not (work / "safe-import-stage").exists()
