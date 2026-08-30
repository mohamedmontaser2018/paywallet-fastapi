from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from .database import Base


class Account(Base):
    __tablename__ = "accounts"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    full_name = Column(String(255), nullable=False)
    hashed_password = Column(String(255), nullable=True)
    balance_cents = Column(BigInteger, nullable=False, default=0)
    is_system = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        # Ordinary accounts may never go negative. The one exception is the
        # internal "system" account, which is the counterparty for external
        # money creation (signup bonuses, admin top-ups) and is expected to
        # carry a negative balance -- see WalletService.deposit / README.
        CheckConstraint(
            "is_system = true OR balance_cents >= 0", name="ck_account_balance_nonnegative"
        ),
    )


class Transfer(Base):
    __tablename__ = "transfers"

    id = Column(Integer, primary_key=True)
    idempotency_key = Column(String(255), unique=True, nullable=False, index=True)
    from_account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False)
    to_account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False)
    amount_cents = Column(BigInteger, nullable=False)
    status = Column(String(32), nullable=False, default="completed")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (CheckConstraint("amount_cents > 0", name="ck_transfer_amount_positive"),)

    ledger_entries = relationship("LedgerEntry", back_populates="transfer")


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False, index=True)
    transfer_id = Column(Integer, ForeignKey("transfers.id"), nullable=False, index=True)
    # Signed amount: negative = debit (money leaving the account), positive
    # = credit (money entering the account). Every transfer writes exactly
    # two rows whose amount_cents sum to zero, so the sum of this column
    # across the *entire* table is always exactly zero -- the core system
    # invariant this project is built to prove.
    amount_cents = Column(BigInteger, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (CheckConstraint("amount_cents != 0", name="ck_ledger_amount_nonzero"),)

    transfer = relationship("Transfer", back_populates="ledger_entries")
