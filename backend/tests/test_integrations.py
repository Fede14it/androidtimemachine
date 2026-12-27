"""Notifications really delivered to a local HTTP server and a local SMTP server, and Prometheus metrics."""

import json
import socketserver
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers import Web, app, backup, run_jobs, write
from pydantic import SecretStr

from atm.config import get_settings
from atm.models import Role

received: list[dict[str, Any]] = []


class Webhook(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        received.append({"auth": self.headers["Authorization"], **body})
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_: Any) -> None:
        pass


class Smtp(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        self.wfile.write(b"220 test\r\n")
        in_message, message = False, b""
        for line in self.rfile:
            if in_message:
                message += line
                if line == b".\r\n":
                    received.append({"mail": message.decode()})
                    in_message = False
                    self.wfile.write(b"250 ok\r\n")
            elif line.upper().startswith(b"DATA"):
                in_message = True
                self.wfile.write(b"354 go\r\n")
            elif line.upper().startswith(b"QUIT"):
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"250 ok\r\n")


@pytest.fixture
def ports() -> Iterator[tuple[int, int]]:
    received.clear()
    servers = [HTTPServer(("127.0.0.1", 0), Webhook), socketserver.TCPServer(("127.0.0.1", 0), Smtp)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield servers[0].server_address[1], servers[1].server_address[1]
    for server in servers:
        server.shutdown()
        server.server_close()


def test_webhook_and_mail_are_delivered(ports: tuple[int, int]) -> None:
    web = Web(Role.ADMIN)
    http, smtp = ports
    hook = {"url": f"http://127.0.0.1:{http}/hook", "token": "segreto"}
    web.ok("POST", "/notification-channels", json={"kind": "webhook", "name": "casa", "config": hook})
    mail = {"host": "127.0.0.1", "port": smtp, "starttls": False, "sender": "a@x.it", "recipient": "b@x.it"}
    web.ok("POST", "/notification-channels", json={"kind": "smtp", "name": "posta", "config": mail})
    assert "segreto" not in json.dumps(web.ok("GET", "/notification-channels"))
    web.ok("POST", "/notifications/test")
    run_jobs()
    hooks = [item for item in received if "auth" in item]
    assert [(item["auth"], item["title"]) for item in hooks] == [("Bearer segreto", "Notifica di prova")]
    assert len([item for item in received if "Notifica di prova" in item.get("mail", "")]) == 1


def test_metrics_need_their_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    http = TestClient(app)
    assert http.get("/metrics").status_code == 404
    monkeypatch.setattr(get_settings(), "metrics_token", SecretStr("prova"))
    assert http.get("/metrics").status_code == 401
    web = Web()
    phone = web.pair()
    write(tmp_path, {"storage/DCIM/a.jpg": b"a"})
    backup(web, phone, tmp_path)
    text = http.get("/metrics", headers={"Authorization": "Bearer prova"}).text
    assert 'atm_backups{status="published"}' in text
    assert f'atm_last_backup_timestamp_seconds{{device_id="{phone.state["device_id"]}"}}' in text
