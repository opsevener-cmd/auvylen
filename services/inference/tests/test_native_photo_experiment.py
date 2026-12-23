"""Synthetic mathematical and image fixtures only; never an accuracy claim."""

import csv
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from aevyra_inference.extractors import BASELINE
from aevyra_inference.native import fit_head
from aevyra_inference.native_data import Collection
from aevyra_inference.native_photo_experiment import ExperimentReview, evaluate, photo_split, run
from PIL import Image


def fake_digests(n):
    return [hashlib.sha256(str(i).encode()).hexdigest() for i in range(n)]


class NativePhotoExperimentTests(unittest.TestCase):
    def test_split_is_exact_deterministic_and_order_independent(self):
        digests = fake_digests(90)
        train, validation = photo_split(digests)
        self.assertEqual((len(train), len(validation)), (72, 18))
        self.assertEqual(set(train) | set(validation), set(range(90)))
        self.assertFalse(set(train) & set(validation))
        reversed_digests = digests[::-1]
        _, other = photo_split(reversed_digests)
        self.assertEqual({digests[i] for i in validation}, {reversed_digests[i] for i in other})
        self.assertNotEqual(photo_split(digests, seed=43), (train, validation))
        with self.assertRaises(ValueError):
            photo_split(digests + [digests[0]])

    def test_evaluation_fits_training_rows_only(self):
        digests = fake_digests(90)
        train, validation = photo_split(digests)
        rng = np.random.default_rng(8)
        x = rng.normal(size=(90, 12))
        y = np.linspace(1, 5, 90)
        subjects = ["shared-fixture-subject"] * 90
        with patch("aevyra_inference.native_photo_experiment.fit_head", wraps=fit_head) as fitted:
            report = evaluate(x, y, digests, subjects, rating_max=5)
        fitted.assert_called_once()
        np.testing.assert_array_equal(fitted.call_args.args[0], x[train])
        np.testing.assert_array_equal(fitted.call_args.args[1], y[train])
        self.assertEqual(report["overlapping_recorded_subjects"], 1)
        self.assertEqual(report["train_photos"], len(train))
        self.assertEqual(report["validation_photos"], len(validation))
        self.assertFalse(report["release_eligible"])
        self.assertFalse(report["checkpoint_written"])
        self.assertFalse(report["independent_test_performed"])
        self.assertNotIn("weights", report)
        changed = y.copy()
        changed[validation] = 5
        another = evaluate(x, changed, digests, subjects, rating_max=5)
        self.assertEqual(report["split_sha256"], another["split_sha256"])

    def test_review_pins_images_to_labels_and_no_checkpoint_is_written(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            images = root / "images"
            images.mkdir()
            labels = root / "labels.csv"
            plan_path = root / "plan.json"
            plan = Collection(
                name="Generated fixture",
                synthetic=True,
                encoder_rights_review="TEST",
                annotator_population="Generated mathematical fixture",
                rating_protocol_reference="TEST",
                rights={
                    "fixture": {
                        "image_license": "TEST",
                        "annotation_license": "TEST",
                        "subject_release": "TEST",
                        "training_permission": "TEST",
                        "derived_weight_permission": "TEST",
                        "reviewer": "TEST",
                        "adult_confirmed": True,
                        "research_allowed": True,
                    }
                },
            )
            plan_path.write_text(plan.model_dump_json())
            digests = []
            with labels.open("w", newline="") as file:
                writer = csv.writer(file)
                writer.writerow(
                    ["image", "subject_id", "rating", "rating_count", "rights_id", "cohort"]
                )
                for i in range(60):
                    path = images / f"{i}.png"
                    Image.new("RGB", (224, 224), (i, i * 2, i * 3)).save(path)
                    digests.append(hashlib.sha256(path.read_bytes()).hexdigest())
                    writer.writerow([path.name, f"fixture-{i}", i % 5 + 1, 3, "fixture", "test"])
            review = ExperimentReview(
                format="auvylen-photo-experiment-review-v1",
                collection_plan_sha256=hashlib.sha256(plan_path.read_bytes()).hexdigest(),
                labels_sha256=hashlib.sha256(labels.read_bytes()).hexdigest(),
                ordered_photos_sha256=hashlib.sha256("".join(digests).encode()).hexdigest(),
                encoder=BASELINE,
                reviewer="FIXTURE ONLY",
                review_reference="FIXTURE ONLY",
                development_only=True,
                subject_and_rater_permissions_verified=True,
                subject_ids_refer_to_depicted_people=True,
                independent_holdout_excluded=True,
            )
            before = sorted(root.iterdir())
            report = run(labels, images, plan_path, review, root, encoder=BASELINE)
            self.assertEqual(report["train_photos"], 48)
            self.assertEqual(report["validation_photos"], 12)
            self.assertTrue(report["synthetic"])
            self.assertEqual(sorted(root.iterdir()), before)
            # A swap keeps the same images and CSV but changes the image-to-rating alignment.
            first, second = images / "0.png", images / "1.png"
            one, two = first.read_bytes(), second.read_bytes()
            first.write_bytes(two)
            second.write_bytes(one)
            with self.assertRaisesRegex(ValueError, "label alignment changed"):
                run(labels, images, plan_path, review, root, encoder=BASELINE)
            with self.assertRaisesRegex(ValueError, "reviewed experiment encoder"):
                run(labels, images, plan_path, review, root)
