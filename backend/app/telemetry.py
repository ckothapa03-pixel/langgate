"""Traces (OpenTelemetry) and metrics (Prometheus text format)."""
import os
from datetime import datetime

from opentelemetry import trace
from sqlalchemy import func, select

from . import tenant
from .db import AuditLog, HITLRequest

tracer = trace.get_tracer("langgate")
DECISIONS = ("APPROVED", "EDITED", "REJECTED")
_provider = None
# Since this process started; edits refused by guardrails leave no database record.
counters = {"guardrail_blocks": 0}


def setup_tracing(app):
    """Send traces only when OTEL_EXPORTER_OTLP_ENDPOINT is set; otherwise spans do nothing."""
    global _provider
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return

    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    if _provider is None:  # the provider can only be set once per process
        _provider = TracerProvider(resource=Resource.create({"service.name": "langgate-api"}))
        _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(_provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="events/stream,metrics",
                                       exclude_spans=["receive", "send"])


def span(name: str, thread_id: str, **attributes):
    """A span that can be searched in Jaeger by langgate.thread_id."""
    values = {f"langgate.{key}": value for key, value in attributes.items()}
    return tracer.start_as_current_span(name, attributes={"langgate.thread_id": thread_id, **values})


def seconds_since(created_at: str, until: str) -> float:
    return (datetime.fromisoformat(until) - datetime.fromisoformat(created_at)).total_seconds()


async def metrics_text(sessions) -> str:
    """Totals for the whole installation, without any organization's names or details."""
    with tenant.system():
        return await _metrics_text(sessions)


async def _metrics_text(sessions) -> str:
    # Read from the database, so the numbers survive a restart.
    async with sessions() as db:
        statuses = (await db.execute(
            select(HITLRequest.status, func.count()).group_by(HITLRequest.status))).all()
        event_counts = (await db.execute(
            select(AuditLog.event_type, func.count()).group_by(AuditLog.event_type))).all()
        waits = (await db.execute(
            select(HITLRequest.created_at, AuditLog.created_at)
            .join(AuditLog, AuditLog.request_id == HITLRequest.id)
            .where(AuditLog.event_type.in_(DECISIONS)))).all()

    async with sessions() as db:
        depth = dict((await db.execute(
            select(HITLRequest.risk_level, func.count())
            .where(HITLRequest.status == "PENDING").group_by(HITLRequest.risk_level))).all())
    totals = dict(event_counts)

    lines = ["# HELP langgate_requests Requests by current status",
             "# TYPE langgate_requests gauge"]
    lines += [f'langgate_requests{{status="{status}"}} {count}' for status, count in sorted(statuses)]
    lines += ["# HELP langgate_events_total Audit events by type",
              "# TYPE langgate_events_total counter"]
    lines += [f'langgate_events_total{{event="{event}"}} {count}' for event, count in sorted(event_counts)]
    lines += ["# HELP langgate_decision_seconds Time from a request being created to a human decision",
              "# TYPE langgate_decision_seconds summary",
              f"langgate_decision_seconds_sum {sum(seconds_since(a, b) for a, b in waits):.3f}",
              f"langgate_decision_seconds_count {len(waits)}"]
    lines += ["# TYPE langgate_queue_depth gauge"]
    lines += [f'langgate_queue_depth{{risk_level="{level}"}} {depth.get(level, 0)}'
              for level in ("CRITICAL", "HIGH", "MEDIUM", "LOW")]
    lines += ["# TYPE langgate_decisions_total counter"]
    lines += [f'langgate_decisions_total{{action="{action}"}} {totals.get(event, 0)}'
              for action, event in (("APPROVE", "APPROVED"), ("EDIT_AND_APPROVE", "EDITED"),
                                    ("REJECT", "REJECTED"))]
    lines += ["# TYPE langgate_sla_breaches_total counter",
              f"langgate_sla_breaches_total {totals.get('EXPIRED', 0)}",
              "# TYPE langgate_guardrail_blocks_total counter",
              f"langgate_guardrail_blocks_total {counters['guardrail_blocks']}",
              "# TYPE langgate_approval_latency_seconds summary",
              f"langgate_approval_latency_seconds_sum {sum(seconds_since(a, b) for a, b in waits):.3f}",
              f"langgate_approval_latency_seconds_count {len(waits)}"]
    return "\n".join(lines) + "\n"
