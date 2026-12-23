from services.payment_service import process_payment


def generate_invoice(customer_id, amount):
    payment = process_payment(amount)
    return {"customer": customer_id, "paid": payment["status"] == "charged", "total": format_total(amount)}


def format_total(amount):
    return f"${amount:.2f}"
