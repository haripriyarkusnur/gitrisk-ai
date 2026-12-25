import os
import tempfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_KEY = _key.public_key()
_folder = tempfile.mkdtemp(prefix="gitrisk-tests-")
os.environ.update({  # set before any application module reads its settings; wins over a developer's .env
    "ENVIRONMENT": "development", "SECRET_KEY": "test-secret-that-is-long-enough-for-anything",
    "DATABASE_URL": os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_folder}/test.db",
    "GITHUB_TOKEN": "", "GITHUB_WEBHOOK_SECRET": "hook-secret", "GITHUB_APP_ID": "42", "GITHUB_APP_SLUG": "gitrisk",
    "GITHUB_CLIENT_ID": "cid", "GITHUB_CLIENT_SECRET": "csecret", "GITHUB_PRIVATE_KEY_PATH": "",
    "GITHUB_PRIVATE_KEY": _key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode(),
    "LLM_PROVIDER": "", "RISK_SCORER": "heuristic", "EMBEDDING_PROVIDER": "hashing", "TASK_BACKEND": "inline",
    "GRAPH_BACKEND": os.environ.get("TEST_GRAPH_BACKEND", "sql"), "PUBLIC_URL": "https://app.example",
})
