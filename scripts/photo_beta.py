"""Run inside the Auvylen API image. See docs/photo-check.md for the Compose commands.

The console accepts only the two pinned artifacts and a separately reviewed release
record. No uploads to a web endpoint, no database writes and no personal images.
"""

import argparse
import hashlib
import json
import math
import os
import sys
import tempfile
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

from aevyra_api.config import Settings
from aevyra_api.photo_check.beta import check_release
from aevyra_api.photo_check.service import PhotoCheckService
from aevyra_inference.engine import EnginePolicyError
from aevyra_inference.photo_ridge import (
    HEAD,
    HEAD_SHA256,
    VERSION,
    VISION,
    VISION_SHA256,
    PhotoRidge,
    Ridge,
)
from PIL import Image
from pydantic import ValidationError
from sqlalchemy.orm import sessionmaker

# filename, SHA-256, maximum bytes. Never take a destination from stdin.
FILES = {
    "ridge": (HEAD, HEAD_SHA256, 6228),
    "encoder": (VISION, VISION_SHA256, 89117001),
    "review": ("release.json", None, 65536),
}


def inspect_file(root: Path, kind: str) -> str:
    name, pin, limit = FILES[kind]
    path = root / name
    if path.is_symlink():
        return "invalid"
    if not path.is_file():
        return "missing"
    if path.stat().st_size > limit:
        return "invalid"
    if pin:
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        return "verified" if digest == pin else "hash_mismatch"
    try:
        # Always enforce deployed policy, even under test settings.
        check_release(root, VERSION, deployed=True)
    except ValidationError:
        return "invalid_schema"
    except EnginePolicyError:
        return "policy_rejected"
    return "policy_passed"


def stage(root: Path, kind: str, stream: BinaryIO) -> None:
    """Only link complete verified files into place. Never overwrite operator data."""
    if (root / "enabled").exists():
        raise ValueError("Disable the beta before installing files")
    name, _, limit = FILES[kind]
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as directory:
        scratch = Path(directory)
        target = scratch / name
        total = 0
        with target.open("xb") as output:
            os.fchmod(output.fileno(), 0o600)
            while chunk := stream.read(1024 * 1024):
                total += len(chunk)
                if total > limit:
                    raise ValueError("Oversize input")
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        if inspect_file(scratch, kind) not in {"verified", "policy_passed"}:
            raise ValueError("Invalid artifact or review")
        os.link(target, root / name)


def self_test(root: Path) -> None:
    """No user data. Check the pinned regression, then the entire CPU image path."""
    head = Ridge.load(root / HEAD)
    for first, expected in ((0, 2.697), (1, 3.050), (10, 3.050)):
        actual = head.predict([first] + [0] * 511)
        if not math.isclose(actual, expected, abs_tol=0.0005):
            raise ValueError("Ridge calibration mismatch")
    image = Image.new("RGB", (320, 400), (90, 165, 110))
    image.paste((190, 80, 55), (24, 90, 210, 355))
    data = BytesIO()
    image.save(data, format="PNG")
    raw = PhotoRidge(root).predict(data.getvalue())
    # Compare before clamping. Allow variation between quantized CPU kernels.
    if not math.isclose(raw, 3.227, abs_tol=0.15):
        raise ValueError("Unexpected pipeline response")


def run(action: str, settings: Settings, stream: BinaryIO) -> tuple[dict[str, object], int]:
    root = settings.private_model_root / "photo-check-beta"
    if root.is_symlink():
        raise ValueError("Unexpected model directory")
    flag = root / "enabled"
    if action == "disable":
        flag.unlink(missing_ok=True)
        return {"flag": False}, 0
    if action.startswith("stage-"):
        kind = action.removeprefix("stage-")
        stage(root, kind, stream)
        return {"installed": kind, "flag": False}, 0

    result: dict[str, object] = {
        "model_version": VERSION,
        "flag": flag.is_file(),
        "photo_check_configuration": PhotoCheckService(sessionmaker(), settings).configuration(),
        **{kind: inspect_file(root, kind) for kind in FILES},
    }
    if action == "status":
        return result, 0
    if action not in {"check", "enable"}:
        raise ValueError("Unknown action")
    if (
        result["ridge"] != "verified"
        or result["encoder"] != "verified"
        or result["review"] != "policy_passed"
    ):
        return {**result, "self_test": "blocked"}, 1
    try:
        self_test(root)
    except Exception as error:
        return {**result, "self_test": "failed", "error_type": type(error).__name__}, 1
    result["self_test"] = "passed"
    if result["photo_check_configuration"] != "ready":
        return result, 1
    if action == "enable" and not flag.is_file():
        # Recheck the private policy after loading the encoder, before publishing.
        check_release(root, VERSION, deployed=True)
        flag.touch(mode=0o600, exist_ok=False)
        result["flag"] = True
    return result, 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=["status", "check", "enable", "disable", *(f"stage-{name}" for name in FILES)],
    )
    args = parser.parse_args()
    try:
        report, exit_code = run(args.action, Settings(), sys.stdin.buffer)
    except Exception as error:
        # Do not serialize validation errors, private references, settings or file paths.
        report, exit_code = {"action": args.action, "error_type": type(error).__name__}, 1
    print(json.dumps(report, sort_keys=True))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
