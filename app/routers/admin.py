from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..deps import verify_admin_key
from ..exceptions import AccountNotFoundError
from ..wallet_service import WalletService

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/deposit", response_model=schemas.TransferOut, dependencies=[Depends(verify_admin_key)])
def deposit(payload: schemas.DepositRequest, db: Session = Depends(get_db)):
    account_id = payload.account_id
    if account_id is None and payload.email is not None:
        target = db.query(models.Account).filter(models.Account.email == payload.email).first()
        if target is None:
            raise HTTPException(status_code=404, detail="account not found")
        account_id = target.id

    if account_id is None:
        raise HTTPException(status_code=400, detail="must supply account_id or email")

    try:
        result = WalletService.deposit(
            db,
            to_account_id=account_id,
            amount_cents=payload.amount_cents,
            idempotency_key=payload.idempotency_key,
        )
    except AccountNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return result
