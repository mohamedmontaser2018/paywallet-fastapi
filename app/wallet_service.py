"""Core double-entry bookkeeping business logic.

Every movement of money is recorded as a *balanced pair* of ledger entries:
a debit (negative amount_cents) on the source account and a credit
(positive amount_cents) on the destination account, for the exact same
amount. This is never done as a bare "balance -= x; balance += y" mutation
without the accompanying ledger rows -- the ledger rows and the
denormalized balance columns are always written in the same DB
transaction, so they can never drift apart.

Three properties are enforced here:

1. Idempotency -- a transfer is uniquely identified by a caller-supplied
   idempotency_key (UNIQUE in the `transfers` table). Replaying the same
   key returns the original result instead of moving money again.
2. Atomicity -- balance check, balance mutation, and the two ledger rows
   all happen inside one DB transaction. Any failure rolls everything
   back; a transfer either fully happens or leaves no trace at all.
3. Concurrency safety -- the source account row is locked with
   `SELECT ... FOR UPDATE` before its balance is read, so two concurrent
   transfers draining the same account are serialized by Postgres itself:
   the second transaction only sees the row after the first commits (or
   rolls back), so it always evaluates the *post-transfer* balance.
"""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models
from .config import settings
from .exceptions import AccountNotFoundError, InsufficientFundsError


class WalletService:
    @staticmethod
    def _get_existing_transfer(db: Session, idempotency_key: str) -> models.Transfer | None:
        return (
            db.query(models.Transfer)
            .filter(models.Transfer.idempotency_key == idempotency_key)
            .first()
        )

    @staticmethod
    def transfer(
        db: Session,
        from_account_id: int,
        to_account_id: int,
        amount_cents: int,
        idempotency_key: str,
        *,
        _allow_negative_source: bool = False,
    ) -> models.Transfer:
        if amount_cents <= 0:
            raise ValueError("amount_cents must be positive")
        if from_account_id == to_account_id:
            raise ValueError("cannot transfer to the same account")

        # --- Idempotency fast path -------------------------------------
        # If this exact key was already processed (by this call or a
        # concurrent one that beat us to it), return the stored result
        # without re-applying any effect.
        existing = WalletService._get_existing_transfer(db, idempotency_key)
        if existing is not None:
            return existing

        try:
            # --- Row lock on the source account -------------------------
            # SELECT ... FOR UPDATE blocks any other transaction trying to
            # lock the same row until we commit or roll back. This is what
            # makes "two concurrent transfers that would collectively
            # overdraw the account" safe: the second transaction's SELECT
            # blocks until the first one finishes, then it re-reads the
            # (now-updated) balance and correctly rejects.
            from_account = db.execute(
                select(models.Account).where(models.Account.id == from_account_id).with_for_update()
            ).scalar_one_or_none()
            if from_account is None:
                raise AccountNotFoundError(from_account_id)

            to_account = db.execute(
                select(models.Account).where(models.Account.id == to_account_id).with_for_update()
            ).scalar_one_or_none()
            if to_account is None:
                raise AccountNotFoundError(to_account_id)

            if not _allow_negative_source and from_account.balance_cents < amount_cents:
                # Roll back immediately -- no transfer row, no ledger
                # entries, no balance mutation. The idempotency key is
                # NOT consumed, so the caller may safely retry it (e.g.
                # after topping up).
                db.rollback()
                raise InsufficientFundsError(
                    from_account_id, amount_cents, from_account.balance_cents
                )

            # --- Atomic balance mutation + balanced ledger pair ---------
            from_account.balance_cents -= amount_cents
            to_account.balance_cents += amount_cents

            transfer_row = models.Transfer(
                idempotency_key=idempotency_key,
                from_account_id=from_account_id,
                to_account_id=to_account_id,
                amount_cents=amount_cents,
                status="completed",
            )
            db.add(transfer_row)
            db.flush()  # assign transfer_row.id

            db.add(
                models.LedgerEntry(
                    account_id=from_account_id,
                    transfer_id=transfer_row.id,
                    amount_cents=-amount_cents,
                )
            )
            db.add(
                models.LedgerEntry(
                    account_id=to_account_id,
                    transfer_id=transfer_row.id,
                    amount_cents=amount_cents,
                )
            )

            db.commit()
            db.refresh(transfer_row)
            return transfer_row

        except IntegrityError:
            # Two concurrent requests carrying the SAME idempotency_key
            # can both pass the fast-path check above (neither had
            # committed yet). The UNIQUE constraint on idempotency_key
            # guarantees only one of them can successfully INSERT the
            # transfer row; the loser rolls back and returns the winner's
            # stored result instead of erroring.
            db.rollback()
            existing = WalletService._get_existing_transfer(db, idempotency_key)
            if existing is not None:
                return existing
            raise

    @staticmethod
    def _get_or_create_system_account(db: Session) -> models.Account:
        account = (
            db.query(models.Account)
            .filter(models.Account.email == settings.SYSTEM_ACCOUNT_EMAIL)
            .first()
        )
        if account is not None:
            return account
        account = models.Account(
            email=settings.SYSTEM_ACCOUNT_EMAIL,
            full_name="System",
            hashed_password=None,
            balance_cents=0,
            is_system=True,
        )
        db.add(account)
        db.commit()
        db.refresh(account)
        return account

    @staticmethod
    def deposit(
        db: Session, to_account_id: int, amount_cents: int, idempotency_key: str
    ) -> models.Transfer:
        """Inject external money into `to_account_id` (signup bonus, admin
        top-up, ...).

        Implemented as an ordinary transfer FROM the internal system
        account, so it goes through the exact same idempotent,
        atomic, ledger-balanced code path as a peer-to-peer transfer. The
        system account is explicitly allowed to go negative (it represents
        money entering the system from the outside world, e.g. a bank),
        which is what keeps the system-wide zero-sum invariant intact even
        though real money is being created: the system account's balance
        becomes the exact negative of everything ever deposited.
        """
        system_account = WalletService._get_or_create_system_account(db)
        return WalletService.transfer(
            db,
            from_account_id=system_account.id,
            to_account_id=to_account_id,
            amount_cents=amount_cents,
            idempotency_key=idempotency_key,
            _allow_negative_source=True,
        )
