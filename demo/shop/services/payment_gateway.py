"""Client for the card processor."""


class GatewayError(Exception):
    pass


def charge(amount, retry=False, timeout=10):
    if amount <= 0:
        raise GatewayError("amount must be positive")
    return {"status": "charged", "amount": amount, "retry": retry, "timeout": timeout}


def refund(charge_id):
    return {"status": "refunded", "charge_id": charge_id}
