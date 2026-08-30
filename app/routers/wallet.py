from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..deps import get_current_account
from ..exceptions import AccountNotFoundError, InsufficientFundsError
from ..wallet_service import WalletService

router = APIRouter(prefix="/wallet", tags=["wallet"])


@router.get("/me", response_model=schemas.AccountOut)
def get_me(current: models.Account = Depends(get_current_account)):
    return current


@router.get("/me/transactions", response_model=list[schemas.LedgerEntryOut])
def get_transactions(
    current: models.Account = Depends(get_current_account), db: Session = Depends(get_db)
):
    entries = (
        db.query(models.LedgerEntry)
        .filter(models.LedgerEntry.account_id == current.id)
        .order_by(models.LedgerEntry.id.desc())
        .all()
    )
    return entries


@router.post("/transfer", response_model=schemas.TransferOut)
def transfer(
    payload: schemas.TransferRequest,
    current: models.Account = Depends(get_current_account),
    db: Session = Depends(get_db),
):
    to_account_id = payload.to_account_id
    if to_account_id is None and payload.to_email is not None:
        target = db.query(models.Account).filter(models.Account.email == payload.to_email).first()
        if target is None:
            raise HTTPException(status_code=404, detail="recipient not found")
        to_account_id = target.id

    if to_account_id is None:
        raise HTTPException(status_code=400, detail="must supply to_account_id or to_email")

    try:
        result = WalletService.transfer(
            db,
            from_account_id=current.id,
            to_account_id=to_account_id,
            amount_cents=payload.amount_cents,
            idempotency_key=payload.idempotency_key,
        )
    except InsufficientFundsError as exc:
        raise HTTPException(status_code=402, detail=str(exc))
    except AccountNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return result
