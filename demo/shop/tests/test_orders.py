from services.order_service import complete_order, order_total


def test_order_total():
    assert order_total([{"price": 2, "qty": 3}]) == 6


def test_complete_order_charges_customer():
    assert complete_order(1, 10)["status"] == "charged"
