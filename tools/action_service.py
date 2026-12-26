"""A stand-in payment and shipping service for local testing. It moves no money.

It shows what a real service must do: check the signature, and never act twice
on the same Idempotency-Key.
"""
import hashlib
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

SECRET = os.getenv("ACTION_SECRET", "")
done: dict[str, str] = {}  # key -> reference. A real service keeps this in its database.


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        timestamp = self.headers.get("X-LangGate-Timestamp", "")
        expected = "sha256=" + hmac.new(SECRET.encode(), timestamp.encode() + b"." + body,
                                        hashlib.sha256).hexdigest()
        key = self.headers.get("Idempotency-Key", "")
        if not key or not hmac.compare_digest(expected, self.headers.get("X-LangGate-Signature", "")):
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
