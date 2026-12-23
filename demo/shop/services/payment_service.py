from services import payment_gateway


def process_payment(amount):
    return payment_gateway.charge(amount)


def refund_payment(charge_id):
    return payment_gateway.refund(charge_id)
