"""A stand-in order, payment and shipping service for local testing. It moves no money.

It shows what a real service must do: check the signature, and never act twice
on the same Idempotency-Key. It also answers GET /status/<key>, so LangGate can confirm an
outcome it did not hear back about.
"""
import hashlib
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import unquote

SECRET = os.getenv("ACTION_SECRET", "")
done: dict[str, str] = {}  # key -> reference. A real service keeps this in its database.


def signed(headers, data: bytes) -> bool:
    timestamp = headers.get("X-LangGate-Timestamp", "")
    expected = "sha256=" + hmac.new(SECRET.encode(), timestamp.encode() + b"." + data,
                                    hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, headers.get("X-LangGate-Signature", ""))


def find_order(order_id: str) -> dict | None:
    if order_id.startswith("E2E-"):  # made up on the spot for the browser tests
        return {"amount_paid": 1000, "currency": "INR", "warranty_until": "2099-01-01"}
    return json.loads(Path(__file__).with_name("orders.json").read_text()).get(order_id)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        order = find_order(self.path.removeprefix("/orders/")) if self.path.startswith("/orders/") else None
        if self.path.startswith("/status/"):  # lets LangGate confirm an outcome by itself
            key = unquote(self.path.removeprefix("/status/"))
            order = {"state": "DONE", "reference": done[key]} if key in done else {"state": "NOT_FOUND"}
        if not signed(self.headers, self.path.encode()):
            self.send_response(401)
        elif order is None:
            self.send_response(404)
        else:
            reply = json.dumps(order).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)
            return
        self.end_headers()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        key = self.headers.get("Idempotency-Key", "")
        if not key or not signed(self.headers, body):
            print("REJECTED: bad signature or no key", flush=True)
            self.send_response(401)
            self.end_headers()
            return
        if key in done:
            print("DUPLICATE ignored:", done[key], flush=True)
        else:
            done[key] = "TEST-" + hashlib.sha256(key.encode()).hexdigest()[:8].upper()
            print("DONE:", self.path.lstrip("/"), json.loads(body), done[key], flush=True)
        reply = json.dumps({"reference": done[key]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", int(os.getenv("PORT", "9100"))), Handler).serve_forever()
