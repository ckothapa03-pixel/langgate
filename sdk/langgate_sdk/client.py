"""For a program that runs outside LangGate and needs a person's approval."""
import time

import httpx

DECIDED = ("APPROVED", "EDITED", "REJECTED", "EXPIRED", "FAILED")


class LangGateClient:
    def __init__(self, url: str, key: str, transport: httpx.BaseTransport | None = None):
        self.http = httpx.Client(base_url=url.rstrip("/") + "/api/v1/agent",
                                 headers={"Authorization": f"Bearer {key}"},
                                 timeout=15, transport=transport)

    def submit(self, external_id: str, tool_name: str, summary: str, args: dict, *,
               editable_fields: list[str] | None = None, risk_level: str = "HIGH",
               reason: str = "") -> dict:
        """Safe to call again with the same external_id: it is queued once."""
        return self._send("POST", "/actions", json={
            "external_id": external_id, "tool_name": tool_name, "summary": summary, "args": args,
            "editable_fields": editable_fields or [], "risk_level": risk_level, "reason": reason})

    def status(self, external_id: str) -> dict:
        return self._send("GET", f"/actions/{external_id}")

    def wait(self, external_id: str, timeout: float = 3600, every: float = 3) -> dict:
        """Returns once a person has decided. Run the action only if "may_execute" is true, and
        use the returned args: the reviewer may have changed them. "may_execute" turns false once
        an outcome is recorded. Save your intent before acting: if your program stops between
        acting and calling done(), LangGate cannot know that it ran."""
        end = time.monotonic() + timeout
        while True:
            result = self.status(external_id)
            if result["status"] in DECIDED or result["status"] == "UNKNOWN":
                return result
            if time.monotonic() >= end:
                raise TimeoutError(f"No decision yet for {external_id}")
            time.sleep(every)

    def done(self, external_id: str, succeeded: bool, reference: str = "") -> dict:
        return self._send("POST", f"/actions/{external_id}/done",
                          json={"succeeded": succeeded, "reference": reference})

    def _send(self, method: str, path: str, **kwargs) -> dict:
        response = self.http.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()
