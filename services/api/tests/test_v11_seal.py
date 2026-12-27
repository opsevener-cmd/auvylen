"""All candidates, rosters and grants here are generated fixtures."""

import json
import os
import tempfile
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
from aevyra_api.studies import v11_seal as seal
from aevyra_inference import v11_candidate, v12_candidate


@unittest.skipUnless(os.name == "posix", "Private seal uses a Linux filesystem")
class SealTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = seal.Store(self.root)
        rng = np.random.default_rng(42)
        x = rng.normal(size=(60, 512))
        x /= np.linalg.norm(x, axis=1, keepdims=True)
        self.candidate = v11_candidate.pack(
            v11_candidate.fit(
                x,
                np.linspace(1, 5, 60),
                np.linspace(2, 4, 60),
                [f"{i:064x}" for i in range(60)],
            )
        )
        self.review = b"fixture review, no real identifiers"
        self.grant = {
            "format": seal.FORMAT,
            "scope": "private_rbf_embeddings_and_review_retention",
            "candidate_sha256": seal.digest(self.candidate),
            "v1_head_sha256": "a" * 64,
            "v1_vision_sha256": "b" * 64,
            "review_sha256": seal.digest(self.review),
            "source_revision": 1,
            "valid_until": (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
            "storage_review_reference": "synthetic-storage-fixture",
            "withdrawal_review_reference": "synthetic-withdrawal-fixture",
            "backup_excluded": True,
        }
        self.valid = True

    def live(self, review: bytes, grant: seal.Grant) -> None:
        if not self.valid or review != self.review or grant.source_revision != 1:
            raise ValueError("fixture source revoked")

    def item(self) -> seal.Sealed:
        raw = json.dumps(self.grant).encode()
        return seal.encode(raw, seal.digest(raw), self.review, self.candidate)

    def test_human_seal_isolated_and_revocable(self) -> None:
        x = np.random.default_rng(72).normal(size=(60, 512))
        x /= np.linalg.norm(x, axis=1, keepdims=True)
        human = v12_candidate.fit(x, np.linspace(1, 5, 60), [f"{i:064x}" for i in range(60)])
        self.grant["format"] = seal.V12_FORMAT
        self.grant["clip_vision_sha256"] = self.grant.pop("v1_vision_sha256")
        del self.grant["v1_head_sha256"]
        with self.assertRaises(ValueError):
            self.item()  # A legacy head under a new grant.
        self.candidate = v12_candidate.pack(human)
        self.grant["candidate_sha256"] = seal.digest(self.candidate)
        item = self.item()
        self.store.purge(check_live=self.live)
        with self.assertRaises(ValueError):
            self.store.seal(item, check_live=self.live)
        root = self.root / "human"
        root.mkdir(mode=0o700)
        store = seal.Store(root, human_only=True)
        with self.assertRaises(ValueError):
            store.seal(item, check_live=self.live)
        store.purge(check_live=self.live)
        pin = store.seal(item, check_live=self.live)
        self.assertEqual(store.open(pin, check_live=self.live).candidate, self.candidate)
        self.valid = False
        self.assertTrue(store.purge(check_live=self.live))
        self.assertFalse((root / seal.FILENAME).exists())

    def test_seal_requires_worker_and_refuses_overwrite(self) -> None:
        item = self.item()
        with self.assertRaises(ValueError):
            self.store.seal(item, check_live=self.live)
        self.store.purge(check_live=self.live)
        pin = self.store.seal(item, check_live=self.live)
        opened = self.store.open(pin, check_live=self.live)
        self.assertEqual(opened.candidate, self.candidate)
        self.assertEqual((self.root / seal.FILENAME).stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            self.store.seal(item, check_live=self.live)
        self.assertEqual(self.store.open(pin, check_live=self.live).sha256, pin)
        self.assertTrue(self.store.revoke())
        self.assertFalse(self.store.revoke())

    def test_revocation_and_stale_worker_refuse_access(self) -> None:
        self.store.purge(check_live=self.live)
        pin = self.store.seal(self.item(), check_live=self.live)
        past = time.time() - seal.LEASE_SECONDS - 1
        os.utime(self.root / seal.HEARTBEAT, (past, past))
        with self.assertRaises(ValueError):
            self.store.open(pin, check_live=self.live)
        self.valid = False
        self.assertTrue(self.store.purge(check_live=self.live))
        self.assertFalse((self.root / seal.FILENAME).exists())

    def test_invalid_pins_and_expiry(self) -> None:
        self.store.purge(check_live=self.live)
        item = self.item()
        self.store.seal(item, check_live=self.live)
        with self.assertRaises(ValueError):
            self.store.open("0" * 64, check_live=self.live)
        future = datetime.now(UTC) + timedelta(minutes=15)
        with patch.object(seal, "datetime", wraps=datetime) as clock:
            clock.now.return_value = future
            self.assertTrue(self.store.purge(check_live=self.live))
        self.assertFalse((self.root / seal.FILENAME).exists())
        self.grant["candidate_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.item()

    def test_tamper_and_transient_failure(self) -> None:
        self.store.purge(check_live=self.live)
        pin = self.store.seal(self.item(), check_live=self.live)

        def unavailable(review: bytes, grant: seal.StorageGrant) -> None:
            raise RuntimeError("fixture dependency unavailable")

        with self.assertRaises(RuntimeError):
            self.store.purge(check_live=unavailable)
        with self.assertRaises(ValueError):
            self.store.open(pin, check_live=self.live)
        self.assertTrue((self.root / seal.FILENAME).exists())
        self.store.purge(check_live=self.live)
        path = self.root / seal.FILENAME
        raw = path.read_bytes()
        path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        self.assertTrue(self.store.purge(check_live=self.live))
        self.assertFalse(path.exists())

    def test_after_write_failure_removes_candidate(self) -> None:
        self.store.purge(check_live=self.live)
        checks = 0

        def revoked(review: bytes, grant: seal.StorageGrant) -> None:
            nonlocal checks
            checks += 1
            if checks == 2:
                raise ValueError("withdrawal during write")

        with self.assertRaises(ValueError):
            self.store.seal(self.item(), check_live=revoked)
        self.assertFalse((self.root / seal.FILENAME).exists())


if __name__ == "__main__":
    unittest.main()
