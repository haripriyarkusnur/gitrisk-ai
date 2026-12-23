from fastapi import APIRouter

from services.billing_service import generate_invoice
from services.order_service import complete_order

router = APIRouter()


@router.post("/orders/{order_id}/complete")
def complete(order_id: int, amount: float):
    return complete_order(order_id, amount)


@router.get("/invoices/{customer_id}")
def invoice(customer_id: int, amount: float):
    return generate_invoice(customer_id, amount)
