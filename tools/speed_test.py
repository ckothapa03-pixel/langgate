"""Times the queue API with many stored requests (SRS NFR-01: p95 under 150 ms).

Run from backend/ against a THROWAWAY PostgreSQL database, because it adds fake rows:
    DATABASE_URL=postgresql+psycopg://... python ../tools/speed_test.py 100000
"""
import os
import random
import statistics
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert

from app.auth import make_token
from app.db import HITLRequest
from app.main import create_app

if not os.getenv("DATABASE_URL"):
    sys.exit("Set DATABASE_URL to a throwaway PostgreSQL database.")
rows = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
headers = {"Authorization": f"Bearer {make_token('admin', 'access', 900)}"}

with TestClient(create_app()) as client:
    engine = create_engine(os.environ["DATABASE_URL"])
    now = datetime.now(timezone.utc)
    with engine.begin() as db:
        for start in range(0, rows, 5000):
            db.execute(insert(HITLRequest), [{
                "id": str(uuid.uuid4()), "thread_id": f"speed-{i}", "checkpoint_id": "x",
                "workflow_name": "warranty_refund_v1", "node_name": "approval_gate_node",
                "tool_name": "issue_refund", "risk_level": random.choice(["LOW", "MEDIUM", "HIGH"]),
                "status": "PENDING" if i % 100 == 0 else "APPROVED",
                "summary": f"Issue INR 400.00 refund for CSO-{i}", "proposed_args": {},
                "args_json_schema": {}, "editable_fields": [], "context_snapshot": {},
                "created_at": (now - timedelta(seconds=i % 3000)).isoformat(),
            } for i in range(start, min(start + 5000, rows))])
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as db:
        db.exec_driver_sql("ANALYZE hitl_requests")

    failed = False
    for name, params in [("open queue", {"state": "open", "limit": 50}),
                         ("decided", {"state": "decided", "limit": 50}),
                         ("risk filter", {"risk_level": "HIGH", "limit": 50}),
                         ("search", {"q": "CSO-4321", "limit": 50})]:
        times = []
        for _ in range(100):
            start = time.perf_counter()
            assert client.get("/api/v1/requests", headers=headers, params=params).status_code == 200
            times.append((time.perf_counter() - start) * 1000)
        p95 = statistics.quantiles(times, n=20)[-1]
        failed |= p95 > 150
        print(f"{name:12} median {statistics.median(times):6.1f} ms   p95 {p95:6.1f} ms")
    sys.exit(1 if failed else 0)
