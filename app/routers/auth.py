import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from .. import models, schemas
from ..config import settings
from ..database import get_db
from ..security import create_access_token, hash_password, verify_password
from ..wallet_service import WalletService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=schemas.AccountOut, status_code=status.HTTP_201_CREATED)
def register(payload: schemas.UserRegister, db: Session = Depends(get_db)):
    existing = db.query(models.Account).filter(models.Account.email == payload.email).first()
    if existing is not None:
        raise HTTPException(status_code=400, detail="email already registered")

    account = models.Account(
        email=payload.email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        balance_cents=0,
    )
    db.add(account)
    db.commit()
    db.refresh(account)

    if settings.SIGNUP_BONUS_CENTS > 0:
        WalletService.deposit(
            db,
            to_account_id=account.id,
            amount_cents=settings.SIGNUP_BONUS_CENTS,
            idempotency_key=f"signup-bonus-{account.id}-{uuid.uuid4()}",
        )
        db.refresh(account)

    return account


@router.post("/login", response_model=schemas.TokenResponse)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    account = db.query(models.Account).filter(models.Account.email == form_data.username).first()
    if account is None or not account.hashed_password or not verify_password(
        form_data.password, account.hashed_password
    ):
        raise HTTPException(status_code=401, detail="invalid email or password")

    token = create_access_token({"sub": str(account.id)})
    return schemas.TokenResponse(access_token=token)
