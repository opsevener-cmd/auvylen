"""Prepare and reconcile private legacy photo/rating permission worksheets."""

import argparse
import csv
import hashlib
import io
import json
import os
import re
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

FORMAT = "auvylen-legacy-private-review-v1"
SCOPE = "private_development_photo_experiment"
MAX_BYTES = 8 * 1024**2
ENCODERS = {"dinov2-vits14-onnx-v1", "rgb-grid-texture-v1"}
PHOTO_IDS = ("photo_id", "contributor_account_id", "binding_sha256", "source_expires_at")
PHOTO_REFS = (
    "subject_release_reference",
    "adult_verification_reference",
    "image_use_rights_reference",
    "independent_rating_review_reference",
)
PHOTO_COLUMNS = (*PHOTO_IDS, "include", "subject_key", *PHOTO_REFS, "exclude_assignment_ids")
RATER_COLUMNS = ("rater_account_id", "include", "rating_reuse_reference")
META_KEYS = (
    "reviewer",
    "review_reference",
    "valid_until",
    "experiment_encoder",
    "encoder_review_reference",
)


class Invalid(ValueError):
    """Safe error, never includes a private worksheet value."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def read_private(path):
    # No symlinks, shared files, or non-regular input (including devices/pipes).
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and stat.S_IMODE(info.st_mode) == 0o600,
            "Private input must be an operator-owned regular file with mode 600",
        )
        raw = file.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES, "Private input exceeds size limit")
    return raw


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate JSON field")
        result[key] = value
    return result


def read_json(raw):
    return json.loads(raw, object_pairs_hook=unique_object)


def write_new(path, raw):
    require(len(raw) <= MAX_BYTES, "Private output exceeds size limit")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(raw)


def json_bytes(value):
    return (json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode()


def write_csv(path, columns, entries):
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    writer.writerows(entries)
    write_new(path, buffer.getvalue().encode())


def private_directory(path):
    info = path.lstat()
    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and stat.S_IMODE(info.st_mode) == 0o700,
        "Worksheet directory must be operator-owned with mode 700",
    )


def uuid_string(value):
    return isinstance(value, str) and str(UUID(value)) == value


def digest(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.utcoffset() is not None, "Timestamp requires a timezone")
    return parsed


def index(rows, field):
    require(isinstance(rows, list), "Invalid roster rows")
    result = {}
    for row in rows:
        key = row[field]
        require(uuid_string(key) and key not in result, "Invalid or duplicate roster identifier")
        result[key] = row
    return result


def load_draft(path):
    raw = read_private(path)
    draft = read_json(raw)
    required = {
        "format",
        "scope",
        "source_id",
        "source_revision",
        "minimum_raters",
        "reviewer",
        "review_reference",
        "valid_until",
        "portraits",
        "raters",
    }
    require(
        required <= draft.keys() <= required | {"experiment_encoder", "encoder_review_reference"},
        "Invalid legacy draft fields",
    )
    require(
        draft["format"] == FORMAT
        and draft["scope"] == SCOPE
        and uuid_string(draft["source_id"])
        and type(draft["source_revision"]) is int
        and draft["source_revision"] >= 0
        and type(draft["minimum_raters"]) is int
        and 3 <= draft["minimum_raters"] <= 30,
        "Invalid legacy draft identity or rating floor",
    )
    require(
        all(draft.get(key) in (None, "") for key in META_KEYS),
        "Use an original unreviewed draft, not a completed manifest",
    )
    photos = index(draft["portraits"], "photo_id")
    raters = index(draft["raters"], "rater_account_id")
    require(1 <= len(photos) <= 3000 and 3 <= len(raters) <= 3000, "Invalid roster size")
    assignment_ids = set()
    used_raters = set()
    for photo in photos.values():
        require(
            set(photo) == {*PHOTO_IDS, "subject_key", *PHOTO_REFS, "ratings"}
            and uuid_string(photo["contributor_account_id"])
            and digest(photo["binding_sha256"])
            and all(photo[key] == "" for key in ("subject_key", *PHOTO_REFS)),
            "Invalid unreviewed portrait",
        )
        timestamp(photo["source_expires_at"])
        assignments = index(photo["ratings"], "assignment_id")
        require(
            draft["minimum_raters"] <= len(assignments) <= 1000,
            "Invalid source rating count",
        )
        photo_raters = set()
        for aid, link in assignments.items():
            rater = link["rater_account_id"]
            require(
                set(link) == {"assignment_id", "rater_account_id", "binding_sha256"}
                and digest(link["binding_sha256"])
                and rater in raters
                and rater != photo["contributor_account_id"]
                and rater not in photo_raters
                and aid not in assignment_ids,
                "Invalid or duplicate source rating",
            )
            photo_raters.add(rater)
            assignment_ids.add(aid)
        used_raters.update(photo_raters)
    require(used_raters == set(raters), "Draft rater roster mismatch")
    for row in raters.values():
        require(
            set(row) == {"rater_account_id", "rating_reuse_reference"}
            and row["rating_reuse_reference"] == "",
            "Invalid unreviewed rater",
        )
    return draft, photos, raters, hashlib.sha256(raw).hexdigest()


def prepare(draft_path, directory):
    draft, photos, raters, pin = load_draft(draft_path)
    # The chosen directory must be new, so an existing review cannot be overwritten.
    directory.mkdir(mode=0o700)
    private_directory(directory)
    write_csv(
        directory / "portraits.csv",
        PHOTO_COLUMNS,
        [
            {key: photo[key] if key in PHOTO_IDS else "" for key in PHOTO_COLUMNS}
            for photo in photos.values()
        ],
    )
    write_csv(
        directory / "raters.csv",
        RATER_COLUMNS,
        [
            {"rater_account_id": rater, "include": "", "rating_reuse_reference": ""}
            for rater in raters
        ],
    )
    # Private lookup for identifying individual votes to exclude; never includes scores.
    write_csv(
        directory / "assignments.csv",
        ("photo_id", "assignment_id", "rater_account_id"),
        [
            {
                "photo_id": photo["photo_id"],
                **{k: link[k] for k in ("assignment_id", "rater_account_id")},
            }
            for photo in photos.values()
            for link in photo["ratings"]
        ],
    )
    write_new(
        directory / "review.json", json_bytes({"draft_sha256": pin, **dict.fromkeys(META_KEYS, "")})
    )
    return {
        "status": "worksheets_prepared",
        "source_revision": draft["source_revision"],
        "portraits": len(photos),
        "primary_ratings": sum(len(p["ratings"]) for p in photos.values()),
        "raters": len(raters),
        "permission_evidence_verified": False,
    }


def worksheet(path, columns, key, expected):
    reader = csv.DictReader(io.StringIO(read_private(path).decode("utf-8-sig"), newline=""))
    require(tuple(reader.fieldnames or ()) == columns, "Unexpected worksheet columns")
    rows = {}
    for row in reader:
        require(None not in row and None not in row.values(), "Malformed worksheet row")
        identity = row[key]
        require(identity in expected and identity not in rows, "Unknown or duplicate worksheet row")
        require(row["include"] in {"yes", "no"}, "Each inclusion decision must be yes or no")
        rows[identity] = row
    require(rows.keys() == expected.keys(), "Worksheet must retain every original row")
    return rows


def reference(value):
    require(isinstance(value, str), "Invalid evidence reference")
    value = value.strip()
    require(
        1 <= len(value) <= 200
        and not re.search(r"\[[^\]\n]{2,80}\]", value)
        and not any(ord(c) < 32 for c in value),
        "Missing or invalid evidence reference",
    )
    return value


def assemble(draft_path, directory, output):
    draft, photos, raters, pin = load_draft(draft_path)
    private_directory(directory)
    private_directory(output.parent)
    meta = read_json(read_private(directory / "review.json"))
    require(
        set(meta) == {"draft_sha256", *META_KEYS} and meta["draft_sha256"] == pin,
        "Worksheet belongs to a different draft",
    )
    reviewed = {
        key: draft[key]
        for key in ("format", "scope", "source_id", "source_revision", "minimum_raters")
    }
    for key in ("reviewer", "review_reference", "encoder_review_reference"):
        reviewed[key] = reference(meta[key])
    require(meta["experiment_encoder"] in ENCODERS, "Select a supported, reviewed encoder")
    reviewed["experiment_encoder"] = meta["experiment_encoder"]
    until = timestamp(meta["valid_until"])
    require(until > datetime.now(UTC), "Review expiry must be in the future")
    reviewed["valid_until"] = meta["valid_until"]

    p_rows = worksheet(directory / "portraits.csv", PHOTO_COLUMNS, "photo_id", photos)
    r_rows = worksheet(directory / "raters.csv", RATER_COLUMNS, "rater_account_id", raters)
    grants = {
        key: reference(row["rating_reuse_reference"])
        for key, row in r_rows.items()
        if row["include"] == "yes"
    }
    selected = []
    used_raters = set()
    for key, row in p_rows.items():
        photo = photos[key]
        require(
            all(row[field] == photo[field] for field in PHOTO_IDS),
            "Immutable portrait worksheet fields changed",
        )
        if row["include"] == "no":
            continue
        require(
            re.fullmatch(r"[A-Za-z0-9_-]{1,80}", row["subject_key"]) is not None,
            "Selected photo needs a pseudonymous depicted-subject key",
        )
        require(until <= timestamp(photo["source_expires_at"]), "Review outlives a selected photo")
        exclusions = (
            row["exclude_assignment_ids"].split(";") if row["exclude_assignment_ids"] else []
        )
        require(
            len(exclusions) == len(set(exclusions))
            and set(exclusions) <= {link["assignment_id"] for link in photo["ratings"]},
            "Unknown or duplicate excluded assignment",
        )
        votes = [
            link
            for link in photo["ratings"]
            if link["rater_account_id"] in grants and link["assignment_id"] not in exclusions
        ]
        require(
            len(votes) >= draft["minimum_raters"],
            "Selected portrait has too few authorized ratings",
        )
        record = dict(photo)
        record["subject_key"] = row["subject_key"]
        for field in PHOTO_REFS:
            record[field] = reference(row[field])
        record["ratings"] = votes
        selected.append(record)
        used_raters.update(link["rater_account_id"] for link in votes)
    require(bool(selected), "No selected portraits")
    reviewed["portraits"] = selected
    reviewed["raters"] = [
        {"rater_account_id": key, "rating_reuse_reference": grants[key]}
        for key in sorted(used_raters)
    ]
    raw = json_bytes(reviewed)
    write_new(output, raw)
    # Candidate only: the independent reviewer must inspect the assembled file
    # against the actual permissions and pin its exact bytes before live validation.
    return {
        "status": "review_candidate_assembled",
        "source_revision": draft["source_revision"],
        "portraits": len(selected),
        "declared_depicted_subjects": len({row["subject_key"] for row in selected}),
        "primary_ratings": sum(len(p["ratings"]) for p in selected),
        "raters": len(used_raters),
        "permission_evidence_verified": False,
        "commercial_clearance": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("prepare", "assemble"):
        sub = commands.add_parser(command)
        sub.add_argument("--draft", required=True, type=Path)
        sub.add_argument("--directory", required=True, type=Path)
        if command == "assemble":
            sub.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.command == "prepare":
            report = prepare(args.draft, args.directory)
        else:
            report = assemble(args.draft, args.directory, args.output)
    except Invalid as exc:
        print(f"Blocked: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error):
        print("Blocked: invalid or inaccessible private worksheet input/output", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
