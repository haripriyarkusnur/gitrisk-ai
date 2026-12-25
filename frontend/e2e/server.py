"""The real API and pipeline with demo data, connected to a simulated GitHub. For browser tests and the demo video.

The simulated GitHub also answers three control paths:
  /control/open  opens pull request #7 and sends the signed webhook
  /control/push  pushes a second commit to it
  /control/pr    shows the check run the way a pull request page would
"""

import hashlib
import hmac
import html
import json
import os
import re
import sys
import threading
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.tests import conftest  # noqa: F401  sets a temporary database and test credentials

API_PORT, GITHUB_PORT = 8011, 8012
os.environ["GITHUB_API_URL"] = f"http://127.0.0.1:{GITHUB_PORT}"
os.environ["PUBLIC_URL"] = "http://localhost:5174"
os.environ["GITRISK_DEMO_PASSWORD"] = os.environ["GITRISK_ADMIN_PASSWORD"] = "browser-test-password"  # noqa: S105

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import select  # noqa: E402

from backend.app.cli import DEMO_EMAIL, create_admin, seed_demo  # noqa: E402
from backend.app.core.config import ROOT  # noqa: E402
from backend.app.core.db import new_session  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.models import Installation, Repository, User  # noqa: E402
from backend.tests.fake_github import INSTALLATION, REPO, REPO_ID, FakeGitHub  # noqa: E402
from demo.pull_requests import RETRY, base_tree  # noqa: E402

github = FakeGitHub()
github.public = True
billing = base_tree()["services/billing_service.py"].replace(
    "    payment = process_payment(amount)\n", "    payment = process_payment(round(amount, 2))\n")


def webhook(action: str, minutes: int) -> bytes:
    body = json.dumps(github.event(action, minutes)).encode()
    signature = "sha256=" + hmac.new(b"hook-secret", body, hashlib.sha256).hexdigest()
    request = urllib.request.Request(f"http://127.0.0.1:{API_PORT}/webhooks/github", body, {
        "Content-Type": "application/json", "X-GitHub-Event": "pull_request", "X-GitHub-Delivery": str(uuid.uuid4()),
        "X-Hub-Signature-256": signature})
    return urllib.request.urlopen(request).read()  # noqa: S310


def pull_request_page() -> bytes:
    checks = [c for c in github.checks.values() if c["head_sha"] == github.head]
    output = checks[-1].get("output") if checks else None
    if output:
        text = html.escape(re.sub(r"\\([\\`*_\[\]<>|!#])", r"\1", output["summary"]))
        text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
        text = re.sub(r"\[Full report\]\((.+?)\)", r'<a href="\1">Full report</a>', text)
        result = f"<h2>GitRisk AI: {html.escape(output['title'])}</h2><div class=t>{text}</div>"
    else:
        result = "<h2>GitRisk AI: in progress</h2>"
    return f"""<!doctype html><title>Simulated GitHub</title><style>
      body{{font:15px/1.5 system-ui;max-width:860px;margin:32px auto;padding:0 20px;color:#1f2328}}
      section{{border:1px solid #d1d9e0;border-radius:6px;padding:4px 20px 18px}} .t{{white-space:pre-line}} i{{color:#59636e}}</style>
      <i>Simulated GitHub page</i><h1>Retry charges #7</h1><p>{REPO}, commit {github.head[:12]}</p>
      <section>{result}</section>""".encode()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def handle_request(self) -> None:
        if self.path == "/control/open":
            github.push("a" * 40, {"services/payment_service.py": RETRY})
            status, body = 200, webhook("opened", 0)
        elif self.path == "/control/push":
            github.push("c" * 40, {"services/billing_service.py": billing})
            status, body = 200, webhook("synchronize", 1)
        elif self.path == "/control/pr":
            status, body = 200, pull_request_page()
        elif self.path == "/favicon.ico":
            status, body = 404, b""
        else:
            content = self.rfile.read(int(self.headers.get("content-length") or 0))
            url = f"http://127.0.0.1:{GITHUB_PORT}{self.path}"
            response = github(httpx.Request(self.command, url, headers=dict(self.headers), content=content))
            status, body = response.status_code, response.content
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        if self.path == "/control/pr":
            self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PATCH = handle_request


if __name__ == "__main__":
    config = Config(ROOT / "alembic.ini")
    config.set_main_option("script_location", str(ROOT / "infrastructure" / "migrations"))
    command.upgrade(config, "head")
    seed_demo()
    create_admin("New Company", "new@gitrisk.local", "New Admin")
    with new_session() as db:
        org = db.scalar(select(User.org_id).where(User.email == DEMO_EMAIL))
        db.add(Installation(id=INSTALLATION, org_id=org, account="acme"))
        db.flush()
        db.add(Repository(org_id=org, installation_id=INSTALLATION, github_id=REPO_ID, full_name=REPO))
        db.commit()
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", GITHUB_PORT), Handler).serve_forever, daemon=True).start()
    uvicorn.run(app, port=API_PORT, log_level="warning")
