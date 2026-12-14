"""Read-only inventory of local Flutter outputs and source-only release claims."""

from __future__ import annotations

import argparse
import json
import re
from html import unescape
from pathlib import Path
from urllib.parse import unquote
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parents[1]
ANDROID_BUILD = "apps/android_shell/build"
APK_FILE = "app/outputs/flutter-apk/app-release.apk"
APK = f"{ANDROID_BUILD}/{APK_FILE}"
PLATFORMS = ("android", "windows")


def has_binary_claim(notes: str) -> bool:
    """Reserve packaging terms for the renderer's explicit negative statements."""
    text = " ".join(unescape(unquote(notes)).casefold().split())
    for disclaimer in (
        "no apk or exe binaries.",
        "no exe installer or portable binary.",
        "no apk, exe, installer, store listing, or trusted-signed binary is included.",
        "no store release.",
        "no trusted windows signing claim.",
        "it does not imply an official binary, store listing, trusted signing, "
        "official pokrov service operation, or production readiness unless those "
        "claims are backed by separate public evidence.",
    ):
        text = text.replace(disclaimer, " ")
    return bool(re.search(
        r"\b(?:apk|aab|exe|msi|msix|appx|installer|binaries|binary|"
        r"trusted[- ]sign(?:ing|ed)|store release|store listing|"
        r"google play|microsoft store)\b",
        text,
    ))


def _under(base: Path, relative: str) -> Path:
    path = base / relative
    if not path.resolve().is_relative_to(base):
        raise ValueError("local build path outside expected output directory")
    return path


def android_output(root: Path) -> tuple[str, list[str]]:
    path = _under(root / ANDROID_BUILD, APK_FILE)
    if not path.exists():
        return "missing", [APK]
    if not path.is_file():
        return "incomplete", [APK]
    try:
        with ZipFile(path) as apk:
            files = {item.filename for item in apk.infolist() if item.file_size > 0}
    except BadZipFile:
        return "incomplete", ["unreadable APK archive"]
    missing = sorted({"AndroidManifest.xml", "classes.dex"} - files)
    if not any(
        re.fullmatch(r"lib/[^/]+/libapp\.so", name)
        and name.removesuffix("libapp.so") + "libflutter.so" in files
        for name in files
    ):
        missing.append("libapp.so and libflutter.so for the same ABI")
    return ("incomplete" if missing else "layout_found"), missing


def _has_pe_header(path: Path) -> bool:
    # Inspect the runner header without executing the binary.
    with path.open("rb") as stream:
        header = stream.read(64)
        if len(header) < 64 or not header.startswith(b"MZ"):
            return False
        stream.seek(int.from_bytes(header[60:64], "little"))
        return stream.read(4) == b"PE\0\0"


def windows_output(root: Path, config: dict) -> tuple[str, list[str]]:
    build = "apps/windows_shell/build/"
    if not config["bundle_root"].startswith(build):
        raise ValueError("unexpected Windows output root")
    bundle = _under(root / build, config["bundle_root"].removeprefix(build))
    files = config["required_files"]
    if not isinstance(files, list) or config["binary_name"] not in files:
        raise ValueError("Windows runner missing from required bundle files")
    missing = []
    for name in files:
        path = _under(bundle, name)
        if not path.is_file() or not path.stat().st_size:
            missing.append(name)
        elif name == config["binary_name"] and not _has_pe_header(path):
            missing.append(f"{name} (invalid PE header)")
    if not bundle.exists():
        return "missing", missing
    return ("incomplete" if missing else "layout_found"), missing


def inspect(root: Path, *, notes: str = "", require: tuple[str, ...] = ()) -> dict:
    def seed(name: str) -> dict:
        return json.loads((root / "config" / f"{name}.seed.json").read_text(encoding="utf-8"))

    inventory = seed("release-blocker-inventory")
    windows = seed("windows-release")
    android = seed("android-device-validation")
    runtime = seed("runtime-artifacts")["libcore"]
    errors = []
    if inventory.get("source_only") is not True or any(
        inventory.get(key) is not False
        for key in ("ships_apk", "ships_exe", "store_release", "trusted_signing_claim")
    ):
        errors.append("Release inventory contradicts the source-only policy.")
    if windows.get("public_approved") is not False or any(
        android["release_claims"].get(key) is not False
        for key in ("official_binary_proof", "trusted_signing", "store_ready", "production_ready")
    ):
        errors.append("Platform approval cannot be granted by a source-only check.")
    if has_binary_claim(notes):
        errors.append("Unexpected binary claim in source-only notes. Keep the canonical disclaimers.")

    outputs = {}
    for platform in PLATFORMS:
        if platform == "android":
            status, missing = android_output(root)
            location = APK
            blockers = ["Separate signing review and physical device audit required."]
        else:
            status, missing = windows_output(root, windows)
            location = windows["bundle_root"]
            blockers = list(windows["blocked_on"])
        asset = runtime["assets"][platform]
        if any(asset.get(field) != "approved" for field in ("binary_review", "license_review")):
            blockers.append("Runtime binary or license review pending.")
        if not re.fullmatch(r"[0-9a-f]{64}", asset["sha256"]):
            blockers.append("Reviewed runtime checksum missing.")
        if platform in require and status != "layout_found":
            errors.append(f"{platform}: required local build output is {status}.")
        outputs[platform] = {
            "path": location,
            "output_status": status,
            "missing_or_invalid": missing,
            "release_blockers": blockers,
        }
    return {
        "schema_version": 1,
        "source_only": True,
        "binary_release_allowed": False,
        "platforms": outputs,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print machine-readable results.")
    parser.add_argument("--notes", type=Path, help="Check rendered source release notes.")
    parser.add_argument(
        "--require-output", choices=PLATFORMS, action="append", default=[],
        help="Fail if this local build layout is absent or incomplete. Repeatable.",
    )
    args = parser.parse_args()
    try:
        notes = args.notes.read_text(encoding="utf-8-sig") if args.notes else ""
        report = inspect(ROOT, notes=notes, require=tuple(args.require_output))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        parser.error(f"cannot check release inputs: {error}")
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("Source-only checklist. Public binary release: BLOCKED.")
        for name, output in report["platforms"].items():
            print(f"{name}: {output['output_status']} ({output['path']})")
            if output["output_status"] == "incomplete":
                print("  missing or invalid: " + ", ".join(output["missing_or_invalid"]))
            for reason in output["release_blockers"]:
                print(f"  - {reason}")
        for error in report["errors"]:
            print(f"FAIL: {error}")
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
