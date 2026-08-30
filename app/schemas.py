from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserRegister(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=255)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    balance_cents: int
    created_at: datetime


class LedgerEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    transfer_id: int
    amount_cents: int
    created_at: datetime


class TransferRequest(BaseModel):
    to_account_id: Optional[int] = None
    to_email: Optional[EmailStr] = None
    amount_cents: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=255)


class TransferOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    idempotency_key: str
    from_account_id: int
    to_account_id: int
    amount_cents: int
    status: str
    created_at: datetime


class DepositRequest(BaseModel):
    account_id: Optional[int] = None
    email: Optional[EmailStr] = None
    amount_cents: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1, max_length=255)
