"""Simulated pull requests against demo/shop. Each maps a path to its new contents (None deletes it)."""

from pathlib import Path

SHOP = Path(__file__).parent / "shop"


def base_tree() -> dict[str, str]:
    return {
        p.relative_to(SHOP).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(SHOP.rglob("*")) if p.is_file() and "__pycache__" not in p.parts
    }


_base = base_tree()
_payment = _base["services/payment_service.py"]

RETRY = _payment.replace(
    "    return payment_gateway.charge(amount)\n",
    "    return payment_gateway.charge(\n        amount,\n        retry=True,\n        timeout=30\n    )\n",
)

PULL_REQUESTS = [
    {
        "number": 284, "title": "Retry card charges on timeout", "author": "demo-dev", "branch": "payment-retry",
        "body": "Adds a retry and a longer timeout to card charges.",
        "changes": {"services/payment_service.py": RETRY},
    },
    {
        "number": 285, "title": "Raise database retry limit", "author": "demo-dev", "branch": "db-retries",
        "body": "Retries transient database errors more often.",
        "changes": {
            "db/connection.py": _base["db/connection.py"]
            .replace("MAX_RETRIES = 1", "MAX_RETRIES = 10")
            .replace('sqlite3.connect("shop.db")', 'sqlite3.connect("shop.db", timeout=60)'),
        },
    },
    {
        "number": 286, "title": "Clarify the README", "author": "demo-writer", "branch": "docs",
        "body": "Documentation only.",
        "changes": {"README.md": _base["README.md"] + "\nRun the tests with `pytest`.\n"},
    },
    {
        "number": 287, "title": "Default receipts to EUR and add a Go exporter", "author": "demo-dev",
        "branch": "eur-receipts", "body": "",
        "changes": {
            "web/src/money.ts": _base["web/src/money.ts"].replace('"USD"', '"EUR"'),
            "exporter/main.go": "package main\n\nfunc main() {}\n",
        },
    },
    {
        "number": 288, "title": "Remove the refund helper", "author": "demo-dev", "branch": "drop-refund",
        "body": "Refunds moved to the back office.",
        "changes": {"services/payment_gateway.py": _base["services/payment_gateway.py"].split("\n\ndef refund")[0] + "\n"},
    },
]
