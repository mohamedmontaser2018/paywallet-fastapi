"""Tests for the double-entry, idempotent, concurrency-safe WalletService.

These run against a real Postgres database (paywallet_test) -- no sqlite,
no mocks -- so that the SELECT ... FOR UPDATE row-locking behavior under
real concurrent connections is actually exercised.
"""

import concurrent.futures

import pytest
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker

from app import models
from app.exceptions import AccountNotFoundError, InsufficientFundsError
from app.wallet_service import WalletService


def test_transfer_success_records_balanced_ledger_pair(db_session, make_account):
    alice = make_account("alice@test.com", balance_cents=10_000)
    bob = make_account("bob@test.com", balance_cents=0)

    result = WalletService.transfer(db_session, alice.id, bob.id, 2_500, "key-1")

    assert result.status == "completed"
    assert result.amount_cents == 2_500

    db_session.refresh(alice)
    db_session.refresh(bob)
    assert alice.balance_cents == 7_500
    assert bob.balance_cents == 2_500

    entries = (
        db_session.query(models.LedgerEntry)
        .filter(models.LedgerEntry.transfer_id == result.id)
        .all()
    )
    assert len(entries) == 2
    assert sorted(e.amount_cents for e in entries) == [-2_500, 2_500]
    assert sum(e.amount_cents for e in entries) == 0


def test_insufficient_funds_rejected_with_no_partial_state(db_session, make_account):
    carl = make_account("carl@test.com", balance_cents=1_000)
    dana = make_account("dana@test.com", balance_cents=0)

    with pytest.raises(InsufficientFundsError):
        WalletService.transfer(db_session, carl.id, dana.id, 5_000, "key-2")

    db_session.refresh(carl)
    db_session.refresh(dana)
    assert carl.balance_cents == 1_000
    assert dana.balance_cents == 0
    assert db_session.query(models.Transfer).count() == 0
    assert db_session.query(models.LedgerEntry).count() == 0


def test_unknown_account_raises_not_found(db_session, make_account):
    alice = make_account("alice2@test.com", balance_cents=1_000)
    with pytest.raises(AccountNotFoundError):
        WalletService.transfer(db_session, alice.id, 999_999, 100, "key-nf")


def test_same_idempotency_key_replayed_does_not_double_move_money(db_session, make_account):
    erin = make_account("erin@test.com", balance_cents=10_000)
    frank = make_account("frank@test.com", balance_cents=0)

    first = WalletService.transfer(db_session, erin.id, frank.id, 3_000, "shared-key")
    second = WalletService.transfer(db_session, erin.id, frank.id, 3_000, "shared-key")

    assert first.id == second.id
    assert first.created_at == second.created_at

    db_session.refresh(erin)
    db_session.refresh(frank)
    assert erin.balance_cents == 7_000
    assert frank.balance_cents == 3_000
    assert db_session.query(models.Transfer).count() == 1
    assert db_session.query(models.LedgerEntry).count() == 2


def test_replaying_idempotency_key_with_different_amount_still_returns_original(
    db_session, make_account
):
    # A client that (bug or not) resends the same key with a different
    # amount still gets the ORIGINAL result back -- the key, not the
    # payload, is authoritative once processed.
    gina = make_account("gina@test.com", balance_cents=10_000)
    hank = make_account("hank@test.com", balance_cents=0)

    first = WalletService.transfer(db_session, gina.id, hank.id, 1_000, "dup-key")
    second = WalletService.transfer(db_session, gina.id, hank.id, 9_999, "dup-key")

    assert first.id == second.id
    assert second.amount_cents == 1_000
    db_session.refresh(gina)
    assert gina.balance_cents == 9_000


def test_concurrent_transfers_that_would_overdraw_only_one_succeeds(
    db_session, make_account, engine_url
):
    """The key concurrency test: balance=100.00, two concurrent transfers
    of 80.00 each fired at the same time. Exactly one must succeed; the
    other must be cleanly rejected; the final balance must be correct
    (never negative, never double-deducted).
    """
    greg = make_account("greg@test.com", balance_cents=10_000)  # $100.00
    holly = make_account("holly@test.com", balance_cents=0)

    thread_engine = create_engine(engine_url, future=True)
    ThreadSession = sessionmaker(bind=thread_engine, future=True)

    results = {}

    def attempt(key):
        session = ThreadSession()
        try:
            r = WalletService.transfer(session, greg.id, holly.id, 8_000, key)  # $80.00
            results[key] = ("ok", r.id)
        except InsufficientFundsError:
            results[key] = ("insufficient", None)
        finally:
            session.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(attempt, "conc-1"), pool.submit(attempt, "conc-2")]
        for f in futures:
            f.result()

    outcomes = [v[0] for v in results.values()]
    assert outcomes.count("ok") == 1, f"expected exactly one success, got {results}"
    assert outcomes.count("insufficient") == 1, f"expected exactly one rejection, got {results}"

    db_session.refresh(greg)
    db_session.refresh(holly)
    assert greg.balance_cents == 2_000  # 10000 - 8000, not negative, not double-deducted
    assert holly.balance_cents == 8_000
    assert greg.balance_cents >= 0

    thread_engine.dispose()


def test_zero_sum_invariant_holds_after_mixed_transfers(db_session, make_account):
    """After deposits, successful transfers, and a rejected overdraft
    attempt, the sum of every ledger entry in the ENTIRE system must be
    exactly zero, in integer cents.
    """
    ivan = make_account("ivan@test.com", balance_cents=0)
    jane = make_account("jane@test.com", balance_cents=0)

    WalletService.deposit(db_session, ivan.id, 10_000, "dep-ivan")
    WalletService.deposit(db_session, jane.id, 5_000, "dep-jane")

    WalletService.transfer(db_session, ivan.id, jane.id, 3_000, "t1")

    with pytest.raises(InsufficientFundsError):
        WalletService.transfer(db_session, ivan.id, jane.id, 999_999, "t2-overdraft")

    WalletService.transfer(db_session, jane.id, ivan.id, 1_000, "t3")

    total = db_session.query(func.sum(models.LedgerEntry.amount_cents)).scalar() or 0
    assert total == 0

    # Sanity: balances reconcile against ledger sums per-account too.
    for acc_id in (ivan.id, jane.id):
        acc = db_session.get(models.Account, acc_id)
        ledger_sum = (
            db_session.query(func.sum(models.LedgerEntry.amount_cents))
            .filter(models.LedgerEntry.account_id == acc_id)
            .scalar()
            or 0
        )
        assert acc.balance_cents == ledger_sum
