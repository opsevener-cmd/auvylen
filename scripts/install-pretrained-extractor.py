"""Operator-only installation of reviewed weights; never invoked by HTTP or workers.

Run on the approved Linux cloud host. No personal photographs are downloaded.
"""

import argparse
import os
import tempfile
from pathlib import Path

from aevyra_inference.extractors import DINOV2, MOBILENET, pinned, verified_weights

NOTICES = {MOBILENET: "mobilenetv3-small", DINOV2: "dinov2"}

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, required=True, help="PRIVATE_MODEL_ROOT/pretrained")
parser.add_argument(
    "--source-file", type=Path, required=True, help="Verified exported embedding ONNX file"
)
parser.add_argument("--extractor", choices=sorted(NOTICES), default=MOBILENET)
args = parser.parse_args()
name, _, size = pinned(args.extractor)
if size is None:
    raise SystemExit("This extractor's graph is not pinned yet; send the export hash first.")
args.root.mkdir(parents=True, exist_ok=True, mode=0o700)
for notice in ("LICENSE", "NOTICE"):
    prefix = NOTICES[args.extractor]
    source_notice = Path(__file__).resolve().parents[1] / f"docs/licenses/{prefix}-{notice}.txt"
    destination = args.root / f"{prefix}-{notice}.txt"
    if not destination.exists():
        with destination.open("xb") as file:
            file.write(source_notice.read_bytes())
        os.chmod(destination, 0o600)
target = args.root / name
if target.exists():
    verified_weights(args.root, args.extractor)
    print("Existing checkpoint verified; no overwrite.")
else:
    with tempfile.TemporaryDirectory(prefix=".install-", dir=args.root) as temporary:
        staged = Path(temporary) / name
        with staged.open("xb") as output:
            os.chmod(staged, 0o600)
            with args.source_file.open("rb") as file:
                output.write(file.read(size + 1))
            output.flush()
            os.fsync(output.fileno())
        verified_weights(Path(temporary), args.extractor)
        # Link atomically and refuse to overwrite a concurrently installed artifact.
        os.link(staged, target)
    print(f"Reviewed {args.extractor} checkpoint installed and SHA-256 verified.")
