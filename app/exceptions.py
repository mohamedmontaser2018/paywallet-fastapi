class InsufficientFundsError(Exception):
    """Raised when a transfer's source account does not have enough balance.

    The transaction is rolled back before this is raised -- no ledger
    entries or transfer records are ever created for a failed transfer.
    """

    def __init__(self, from_account_id: int, requested_cents: int, available_cents: int):
        self.from_account_id = from_account_id
        self.requested_cents = requested_cents
        self.available_cents = available_cents
        super().__init__(
            f"account {from_account_id} has insufficient funds: "
            f"requested {requested_cents}, available {available_cents}"
        )


class AccountNotFoundError(Exception):
    def __init__(self, account_id):
        self.account_id = account_id
        super().__init__(f"account {account_id} not found")
