"""Account erasure against PostgreSQL, where the append-only triggers are enforced."""

from uuid import uuid4

import pytest
from aevyra_api.accounts import AccountService
from aevyra_api.admin_models import AdminAudit
from aevyra_api.commercial.models import now
from aevyra_api.commercial.state import DomainError
from aevyra_api.config import Settings
from aevyra_api.credits.ledger import append_credit, lock_wallet
from aevyra_api.credits.models import AccountSession, CreditTransaction, User, Wallet
from aevyra_api.erasure import AccountErasure
from aevyra_api.owner import provision
from aevyra_api.photo_check.models import PhotoCheckAnalysis
from aevyra_api.research.models import ResearchJob
from sqlalchemy import func, select
from test_postgres_commercial import postgres_services

pytestmark = pytest.mark.integration
PASSWORD = "correct horse battery staple"


def test_postgres_erasure_keeps_ledger_and_forfeits_balance():
    with postgres_services() as (sessions, *_):
        settings = Settings(api_environment="test", _env_file=None)
        user, _ = AccountService(sessions, settings).register("pg-erase", PASSWORD)
        with sessions.begin() as session:
            append_credit(
                session,
                lock_wallet(session, user.id),
                amount=12,
                kind="PROMOTION",
                reference_type="test",
                reference_id="fixture",
                key=str(uuid4()),
            )
            session.add(
                PhotoCheckAnalysis(
                    user_id=user.id,
                    day=now().date(),
                    status="COMPLETED",
                    photo_count=1,
                    language="en",
                    model="synthetic",
                    prompt_version="p1",
                    consent_version="v1",
                    reserved_micro_usd=10,
                    result={"technique": 7},
                    funding="free_signup",
                )
            )
            session.add(
                ResearchJob(
                    user_id=user.id,
                    request_key="job",
                    provider="synthetic",
                    status="RUNNING",
                    payload={"private": True},
                )
            )

        erasure = AccountErasure(sessions, settings)
        result = erasure.erase_self(user.id, delete_photos=False)
        assert result["counts"]["credits_forfeited"] == 12

        with sessions() as session:
            stored = session.get(User, user.id)
            assert stored.erased_at is not None
            assert stored.login_identifier == "deleted:" + stored.public_user_id
            wallet = session.scalar(select(Wallet).where(Wallet.user_id == user.id))
            amounts = session.scalars(
                select(CreditTransaction.amount).where(CreditTransaction.wallet_id == wallet.id)
            ).all()
            assert wallet.cached_balance == 0 and sorted(amounts) == [-12, 12]
            for model in (PhotoCheckAnalysis, ResearchJob, AccountSession):
                count = select(func.count()).select_from(model).where(model.user_id == user.id)
                assert session.scalar(count) == 0
            assert session.scalar(select(AdminAudit.action)) == "account.erase"

        with pytest.raises(DomainError, match="already been deleted"):
            erasure.erase_self(user.id, delete_photos=False)
        provision(sessions, PASSWORD)
        with sessions() as session:
            owner_id = session.scalar(select(User.id).where(User.role == "owner"))
        with pytest.raises(DomainError, match="Owner account cannot be deleted"):
            erasure.erase_self(owner_id, delete_photos=False)
