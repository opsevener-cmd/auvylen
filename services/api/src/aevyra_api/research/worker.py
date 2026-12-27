"""CPU worker now; a separately deployed worker can select the gpu queue later."""

import ctypes
import gc
import logging
import signal
import sys
import time

from aevyra_inference.aesthetic_checkpoint import SLUG as AESTHETIC
from aevyra_inference.engine import EngineRegistry
from aevyra_inference.mock import MockScoringEngine

from aevyra_api.aesthetic.execution import AestheticExecution
from aevyra_api.aesthetic.service import AestheticService
from aevyra_api.config import Settings
from aevyra_api.database import DependencyChecks
from aevyra_api.logging import configure_logging
from aevyra_api.preferences.execution import CustomExecution
from aevyra_api.preferences.service import PreferenceService
from aevyra_api.preferences.training import ModelService
from aevyra_api.research.jobs import ResearchQueue
from aevyra_api.research.lease import HEARTBEAT, LeaseHeartbeat
from aevyra_api.research.native_preview import NativePreview
from aevyra_api.studies.service import Studies
from aevyra_api.studies.v11_seal_operator import cleanup as cleanup_v11

logger = logging.getLogger("aevyra.worker")
# glibc keeps freed heap pages (decoded images, ONNX buffers) mapped after a job finishes.
_LIBC = ctypes.CDLL(None) if sys.platform == "linux" else None


def release_memory() -> None:
    """Drop per-job models and buffers so an idle worker returns to its baseline footprint.

    Extractors and checkpoints are created per job and never cached, so after collection
    nothing references them; malloc_trim then hands the freed pages back to the host.
    """
    gc.collect()
    trim = getattr(_LIBC, "malloc_trim", None)
    if trim is not None:
        trim(0)


def run_one(queue: ResearchQueue) -> bool:
    lease = queue.claim()
    if lease is None:
        return False
    try:
        with LeaseHeartbeat(queue, lease) as heartbeat:
            if lease.provider == "auvylen-native" and lease.kind == "SCORE":
                NativePreview(queue.sessions, queue.settings).execute(lease, heartbeat)
                return True
            if lease.provider == "custom":
                execution = CustomExecution(queue, lease, heartbeat)
                saved = execution.train() if lease.kind == "TRAIN" else execution.predict()
                if saved:
                    logger.info("custom_job_finished", extra={"analysis_id": str(lease.id)})
                return True
            if lease.provider == AESTHETIC and lease.kind == "SCORE":
                if AestheticExecution(queue, lease, heartbeat).score():
                    logger.info("aesthetic_job_finished", extra={"analysis_id": str(lease.id)})
                return True
            if lease.kind != "SCORE" or lease.provider != "mock":
                raise RuntimeError("Requested model or training implementation unavailable")
            score = EngineRegistry([MockScoringEngine()]).score(
                "mock",
                f"auvylen-research:{lease.id}".encode(),
                production=queue.settings.api_environment == "production",
            )
            heartbeat.check()
            if queue.finish(lease, score.model_dump(mode="json")):
                logger.info("research_job_finished", extra={"analysis_id": str(lease.id)})
    except Exception as exc:
        queue.finish(lease, None)
        if lease.provider == "custom":
            CustomExecution(queue, lease, LeaseHeartbeat(queue, lease)).fail()
        if lease.provider == AESTHETIC:
            AestheticExecution(queue, lease, LeaseHeartbeat(queue, lease)).fail()
        logger.error("research_job_failed", extra={"error_type": type(exc).__name__})
    finally:
        if lease.provider == "auvylen-native":
            NativePreview(queue.sessions, queue.settings).purge()
        release_memory()
    return True


def main() -> None:
    settings = Settings()
    configure_logging(settings.log_level)
    if not settings.research_mode:
        raise SystemExit("Worker requires explicit RESEARCH_MODE=true")
    checks = DependencyChecks(settings)
    queue = ResearchQueue(checks.sessions, settings)
    stopping = False
    last_cleanup = 0.0

    def stop(signum: int, frame: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        while not stopping:
            try:
                checks.database()
                checks.cache()
                if time.monotonic() - last_cleanup >= 60:
                    try:
                        if cleanup_v11(checks.engine, settings):
                            logger.info("v11_private_candidate_revoked")
                    except Exception as exc:
                        # A candidate cleanup failure must not block unrelated retention/jobs.
                        logger.error(
                            "v11_candidate_cleanup_failure",
                            extra={"error_type": type(exc).__name__},
                        )
                    try:
                        if cleanup_v11(checks.engine, settings, human_only=True):
                            logger.info("v12_private_candidate_revoked")
                    except Exception as exc:
                        # A candidate cleanup failure must not block unrelated retention/jobs.
                        logger.error(
                            "v12_candidate_cleanup_failure",
                            extra={"error_type": type(exc).__name__},
                        )
                    ModelService(checks.sessions, settings).purge()
                    PreferenceService(checks.sessions, settings).purge()
                    AestheticService(checks.sessions, settings).purge()
                    NativePreview(checks.sessions, settings).purge()
                    Studies(checks.sessions, settings).purge()
                    last_cleanup = time.monotonic()
                checks.redis.set(
                    "auvylen:worker:heartbeat:" + settings.worker_queue, str(time.time()), ex=120
                )
                run_one(queue)
                HEARTBEAT.touch(mode=0o600)
            except Exception as exc:
                logger.error("worker_dependency_failure", extra={"error_type": type(exc).__name__})
            time.sleep(1)
    finally:
        checks.close()


if __name__ == "__main__":
    main()
