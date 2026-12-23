from db.connection import get_connection
from services.payment_service import process_payment


def complete_order(order_id, amount):
    payment = process_payment(amount)
    if payment["status"] == "charged":
        conn = get_connection()
        conn.execute("UPDATE orders SET status = 'paid' WHERE id = ?", (order_id,))
    return payment


def order_total(items):
    return sum(item["price"] * item["qty"] for item in items)
