"""Simulated history for the demo organization. None of this describes a real company or outage."""

INCIDENTS = [
    {
        "key": "INC-102", "title": "Customers charged twice after payment retry was enabled", "days_ago": 120,
        "description": "Card charges that timed out were retried and some customers were charged twice.",
        "component": "services/payment_service", "incident_type": "integration", "severity": "SEV1", "language": "python",
        "root_cause": "process_payment retried payment_gateway.charge without an idempotency key.",
        "resolution": "Retries were disabled and an idempotency key was added to the gateway client.",
        "related_pull_requests": [241],
    },
    {
        "key": "INC-087", "title": "Database connections exhausted by retry loop", "days_ago": 200,
        "description": "A higher database retry limit opened a new connection on every attempt until the pool was exhausted.",
        "component": "db/connection", "incident_type": "database", "severity": "SEV2", "language": "python",
        "root_cause": "with_retry opened a new connection per attempt and never closed it.",
        "resolution": "The retry limit was lowered to 1.", "related_pull_requests": [198],
    },
    {
        "key": "INC-095", "title": "Search page slow after index change", "days_ago": 150,
        "description": "Product search latency rose because an index was dropped.", "component": "services/search",
        "incident_type": "performance", "severity": "SEV3", "language": "python",
        "root_cause": "A migration removed an index that search relied on.", "resolution": "The index was restored.",
    },
]

# (component, days ago, regressed within the 7-day window)
DEPLOYMENTS = [
    *[("services/payment_service", d, d in {120, 60}) for d in (180, 150, 120, 90, 60, 30)],
    *[("db/connection", d, d == 200) for d in (220, 200, 160, 110, 70, 20)],
]
