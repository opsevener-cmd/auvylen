import os
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from aevyra_inference.photo_ridge import HEAD, PhotoRidge, Ridge, clamp, pixels
from PIL import Image


def test_center_crop_rgb_normalization_and_chw():
    image = Image.new("RGB", (896, 448), "black")
    image.paste((255, 128, 0), (224, 0, 672, 448))
    output = BytesIO()
    image.save(output, "PNG")
    tensor = pixels(output.getvalue())
    assert tensor.shape == (1, 3, 224, 224)
    assert tensor.dtype == np.float32 and tensor.flags.c_contiguous
    rgb = (np.array([1.0, 128 / 255, 0]) - [0.48145466, 0.4578275, 0.40821073]) / [
        0.26862954,
        0.26130258,
        0.27577711,
    ]
    for column in (2, 112, 221):
        np.testing.assert_allclose(tensor[0, :, 112, column], rgb, atol=1e-6)


def test_ridge_l2_dimensions_and_clamping():
    coef = np.zeros(512)
    coef[:2] = [3, -6]
    head = Ridge(coef, 2)
    assert head.predict(np.zeros(512)) == 2
    assert head.predict(coef * 9) == pytest.approx(2 + np.linalg.norm(coef))
    assert clamp(head.predict(coef)) == 7
    assert clamp(head.predict(-coef)) == 1
    assert clamp(3.05) == 3.05
    for invalid in (np.zeros(511), np.ones((1, 512)), np.full(512, np.nan)):
        with pytest.raises(ValueError):
            head.predict(invalid)
    with pytest.raises(ValueError):
        clamp(float("nan"))


def test_corrupt_checkpoint_is_rejected_before_loading(tmp_path):
    (tmp_path / HEAD).write_bytes(b"wrong checkpoint")
    with pytest.raises(ValueError, match="Unexpected Ridge"):
        PhotoRidge(tmp_path)


@pytest.mark.skipif(not os.getenv("PHOTO_BETA_TEST_ROOT"), reason="Private model files required")
def test_private_release_vectors_and_encoder():
    model = PhotoRidge(Path(os.environ["PHOTO_BETA_TEST_ROOT"]))
    e0 = np.eye(1, 512)[0]
    assert model.head.predict(np.zeros(512)) == pytest.approx(2.697, abs=0.0005)
    assert model.head.predict(e0) == pytest.approx(3.050, abs=0.0005)
    assert model.head.predict(30 * e0) == model.head.predict(e0)
    # No real photos or private test data. Exercise the actual ONNX session.
    image = Image.new("RGB", (320, 400), (90, 165, 110))
    output = BytesIO()
    image.save(output, "PNG")
    assert np.isfinite(model.predict(output.getvalue()))
