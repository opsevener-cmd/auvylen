"""Synthetic worksheet tests; no real subjects, permissions or ratings."""

import csv
import json
import runpy
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "legacy-supplement.py"
S = runpy.run_path(str(SCRIPT))


def uid(i):
    return str(UUID(int=i))


class TestSupplement(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.draft = self.root / "draft.json"
        self.directory = self.root / "worksheets"
        self.output = self.root / "candidate.json"
        self.future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        self.d = {
            "format": S["FORMAT"],
            "scope": S["SCOPE"],
            "source_id": uid(1),
            "source_revision": 2123,
            "minimum_raters": 3,
            "reviewer": "",
            "review_reference": "",
            "valid_until": "",
            "portraits": [
                {
                    "photo_id": uid(100 + p),
                    "contributor_account_id": uid(10),
                    "binding_sha256": "a" * 64,
                    "source_expires_at": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
                    "subject_key": "",
                    **dict.fromkeys(S["PHOTO_REFS"], ""),
                    "ratings": [
                        {
                            "assignment_id": uid(1000 + p * 10 + r),
                            "rater_account_id": uid(20 + r),
                            "binding_sha256": "b" * 64,
                        }
                        for r in range(4)
                    ],
                }
                for p in range(2)
            ],
            "raters": [
                {"rater_account_id": uid(20 + r), "rating_reuse_reference": ""} for r in range(4)
            ],
        }
        S["write_new"](self.draft, S["json_bytes"](self.d))
        self.report = S["prepare"](self.draft, self.directory)

    def edit_csv(self, name, edit):
        path = self.directory / name
        with path.open(newline="") as file:
            reader = csv.DictReader(file)
            rows = list(reader)
            fields = reader.fieldnames
        edit(rows)
        with path.open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def fill(self):
        def photos(rows):
            for i, row in enumerate(rows):
                row.update(
                    {
                        "include": "yes",
                        "subject_key": f"synthetic-subject-{i}",
                        **dict.fromkeys(S["PHOTO_REFS"], f"fixture-evidence-{i}"),
                    }
                )

        def raters(rows):
            for row in rows:
                row.update({"include": "yes", "rating_reuse_reference": "fixture-rater"})

        self.edit_csv("portraits.csv", photos)
        self.edit_csv("raters.csv", raters)
        path = self.directory / "review.json"
        meta = json.loads(path.read_text())
        meta.update(
            {
                "reviewer": "fixture-reviewer",
                "review_reference": "fixture-review",
                "valid_until": self.future,
                "experiment_encoder": "dinov2-vits14-onnx-v1",
                "encoder_review_reference": "fixture-encoder",
            }
        )
        path.write_text(json.dumps(meta))

    def assemble(self):
        return S["assemble"](self.draft, self.directory, self.output)

    def test_prepare_has_no_approvals_and_protects_files(self):
        self.assertEqual(self.report["primary_ratings"], 8)
        self.assertFalse(self.report["permission_evidence_verified"])
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        for file in self.directory.iterdir():
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            self.assemble()
        self.assertFalse(self.output.exists())

    def test_distinct_subjects_one_contributor_and_excluded_rating(self):
        self.fill()
        self.edit_csv(
            "portraits.csv", lambda rows: rows[0].update(exclude_assignment_ids=uid(1000))
        )
        result = self.assemble()
        self.assertEqual(result["declared_depicted_subjects"], 2)
        self.assertEqual(result["primary_ratings"], 7)
        self.assertFalse(result["commercial_clearance"])
        self.assertFalse(result["permission_evidence_verified"])
        reviewed = json.loads(self.output.read_text())
        self.assertEqual(reviewed["source_revision"], 2123)
        self.assertEqual(reviewed["portraits"][0]["ratings"], self.d["portraits"][0]["ratings"][1:])
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            self.assemble()

    def test_no_rater_grant_below_floor(self):
        self.fill()
        self.edit_csv("raters.csv", lambda rows: [row.update(include="no") for row in rows[:2]])
        with self.assertRaisesRegex(ValueError, "too few"):
            self.assemble()

    def test_no_evidence(self):
        self.fill()
        self.edit_csv("portraits.csv", lambda rows: rows[0].update(subject_release_reference=""))
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.assemble()

    def test_changed_immutable_photo(self):
        self.fill()
        self.edit_csv("portraits.csv", lambda rows: rows[0].update(binding_sha256="c" * 64))
        with self.assertRaisesRegex(ValueError, "Immutable"):
            self.assemble()

    def test_wrong_assignment(self):
        self.fill()
        self.edit_csv(
            "portraits.csv", lambda rows: rows[0].update(exclude_assignment_ids=uid(1010))
        )
        with self.assertRaisesRegex(ValueError, "excluded assignment"):
            self.assemble()

    def test_draft_changed(self):
        self.fill()
        self.draft.write_bytes(self.draft.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "different draft"):
            self.assemble()

    def test_duplicate_or_removed_row(self):
        self.fill()
        self.edit_csv("raters.csv", lambda rows: rows.append(rows[0]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.assemble()

    def test_expiry(self):
        self.fill()
        meta_file = self.directory / "review.json"
        meta = json.loads(meta_file.read_text())
        meta["valid_until"] = (datetime.now(UTC) + timedelta(days=5)).isoformat()
        meta_file.write_text(json.dumps(meta))
        with self.assertRaisesRegex(ValueError, "outlives"):
            self.assemble()

    def test_exclude_portrait_and_unused_rater(self):
        self.fill()
        self.edit_csv(
            "portraits.csv",
            lambda rows: (
                rows[0].update(include="no"),
                rows[1].update(exclude_assignment_ids=uid(1010)),
            ),
        )
        result = self.assemble()
        self.assertEqual(result["portraits"], 1)
        self.assertEqual(result["raters"], 3)

    def test_insecure_file(self):
        self.fill()
        (self.directory / "raters.csv").chmod(0o644)
        with self.assertRaisesRegex(ValueError, "mode 600"):
            self.assemble()


if __name__ == "__main__":
    unittest.main()
