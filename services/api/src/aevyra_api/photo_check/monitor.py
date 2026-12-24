"""Read-only photo check summary for the operator: counts and states, never a person.

    dc exec -T api python -m aevyra_api.photo_check.monitor --days 7

No account, analysis or photo identifiers, scores, review references or secrets are read into
the report. It does not call Google and changes nothing.
"""

import argparse
import json
import sys
from collections import Counter
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from aevyra_api.commercial.models import now
from aevyra_api.config import Settings
from aevyra_api.database import build_engine
from aevyra_api.photo_check.models import PhotoCheckAnalysis, PhotoCheckBudgetDay
from aevyra_api.photo_check.native import NATIVE_MODELS, NativeCheckService
from aevyra_api.photo_check.service import SCREENING, PhotoCheckService


def report(sessions: sessionmaker[Session], settings: Settings, days: int) -> dict[str, object]:
    gemini = PhotoCheckService(sessions, settings)
    status: Counter[str] = Counter()
    screenings: Counter[str] = Counter()
    failures: Counter[str] = Counter()
    photos: Counter[str] = Counter()
    with sessions() as session:
        rows = session.execute(
            select(
                PhotoCheckAnalysis.status,
                PhotoCheckAnalysis.failure_reason,
                PhotoCheckAnalysis.result,
                PhotoCheckAnalysis.prompt_version,
            ).where(PhotoCheckAnalysis.created_at >= now() - timedelta(days=days))
        )
        for state, failure, result, prompt in rows:
            (screenings if prompt == SCREENING else status)[state.lower()] += 1
            if failure:
                failures[failure] += 1
            items = result.get("photos") if isinstance(result, dict) else None
            for photo in items if isinstance(items, list) else []:
                if not photo.get("usable"):
                    photos["refused"] += 1
                elif photo.get("quality_passed"):
                    photos["passed_quality"] += 1
                else:
                    photos["below_quality"] += 1
        budget = session.get(PhotoCheckBudgetDay, gemini.today())
    attached = settings.private_model_root / "photo-check-beta" / "enabled"
    return {
        "days": days,
        "gemini": gemini.configuration(),
        "gemini_checks": dict(status),
        "v1_screenings": dict(screenings),
        "gemini_failures": dict(failures),
        # Only "passed_quality" photos can carry the V1 score added to the Gemini check.
        "photos": dict(photos),
        "spent_today_usd": round((budget.spent_micro_usd if budget else 0) / 1_000_000, 4),
        "v1_score_in_gemini_check": attached.is_file(),
        "standalone": {
            slug: NativeCheckService(sessions, settings, model, gemini).availability()
            for slug, model in NATIVE_MODELS.items()
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Photo check counts and states, read-only.")
    parser.add_argument("--days", type=int, default=7, choices=range(1, 31), metavar="1-30")
    args = parser.parse_args()
    settings = Settings()
    engine = build_engine(settings)
    try:
        result = report(sessionmaker(engine, expire_on_commit=False), settings, args.days)
    except Exception as error:
        print(json.dumps({"error_type": type(error).__name__}))
        return 1
    finally:
        engine.dispose()
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
