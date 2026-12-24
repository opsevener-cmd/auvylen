"""Local safeguards for standalone Auvylen models.

The Gemini check refuses photos without a person, with several people, of a possible minor,
or with explicit content, and holds back weak photos. A standalone model has no Gemini
answer to rely on, so each of those jobs needs a local replacement. All are required: a
missing or failing safeguard means no score.

Age is never estimated to admit anyone. Adulthood comes from the user's statement; the
"minor" safeguard may only refuse.
"""

from collections.abc import Mapping
from io import BytesIO
from typing import Protocol

from aevyra_contracts.photo_check import NativeRefusal
from PIL import Image, ImageFilter, ImageStat

# Order matters only for which neutral message is shown.
REQUIRED = ("explicit", "minor", "person", "quality")
# Quality feedback may be specific. Every other refusal stays neutral.
NEUTRAL: frozenset[NativeRefusal] = frozenset({"no_person", "not_a_photo", "cannot_analyse"})


class Safeguard(Protocol):
    def refuse(self, payload: bytes) -> NativeRefusal | None:
        """The reason to refuse this photo, or None. Raise if the check cannot run."""
        ...


Safeguards = Mapping[str, Safeguard]
# Deliberately empty. Add an entry only after its implementation, licence and validation
# results are reviewed (docs/photo-models.md). Nothing in the environment can fill this.
REVIEWED: Safeguards = {}


def complete(safeguards: Safeguards) -> bool:
    return all(name in safeguards for name in REQUIRED)


def first_refusal(safeguards: Safeguards, payload: bytes) -> NativeRefusal | None:
    for name in REQUIRED:
        reason = safeguards[name].refuse(payload)
        if reason is not None:
            if name != "quality" and reason not in NEUTRAL:
                raise ValueError("Safeguard returned a specific reason")
            return reason
    return None


class BasicQuality:
    """Resolution, exposure and blur only. Its limits are provisional: they have not been
    compared with the Gemini quality gate on real, consented photos, so it is not in REVIEWED.
    """

    MIN_EDGE = 320
    DARK, BRIGHT = 40.0, 225.0
    MIN_EDGE_VARIANCE = 25.0

    def refuse(self, payload: bytes) -> NativeRefusal | None:
        with Image.open(BytesIO(payload), formats=["JPEG", "PNG"]) as image:
            if min(image.size) < self.MIN_EDGE:
                return "too_small"
            grey = image.convert("L")
        grey.thumbnail((512, 512))
        brightness = ImageStat.Stat(grey).mean[0]
        if brightness < self.DARK:
            return "too_dark"
        if brightness > self.BRIGHT:
            return "too_bright"
        edges = grey.filter(ImageFilter.FIND_EDGES)
        # The filter leaves an unfiltered border.
        inner = edges.crop((2, 2, edges.width - 2, edges.height - 2))
        return "blurry" if ImageStat.Stat(inner).var[0] < self.MIN_EDGE_VARIANCE else None
