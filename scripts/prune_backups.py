"""Local production archives. Dry run unless explicitly invoked with --apply."""

import argparse
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

ARCHIVE = re.compile(r"auvylen-([0-9]{8}T[0-9]{6}Z)\.tar\.gz\.gpg(?:\.sha256|\.partial)?")
# Leave four 15-minute timer opportunities before the 16-day ceiling.
AGE = timedelta(days=16) - timedelta(hours=1)


def prune(root: Path, now: datetime, *, apply: bool) -> int:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected native backup directory")
    count = 0
    invalid = 0
    for path in root.iterdir():
        match = ARCHIVE.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            continue
        try:
            stamp = datetime.strptime(match[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        except ValueError:
            invalid += 1
            continue
        if stamp <= now - AGE:
            if apply:
                path.unlink(missing_ok=True)
            count += 1
    if invalid:
        raise ValueError(f"Unrecognized UTC archive timestamps: {invalid}")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    n = prune(Path("/var/backups/auvylen"), datetime.now(UTC), apply=args.apply)
    print("expired_files_removed" if args.apply else "expired_files_found", n)
