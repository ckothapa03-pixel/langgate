from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from test_api import client, decide, start  # noqa: F401  (client is a fixture)

spans = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(spans))
trace.set_tracer_provider(provider)


def test_metrics_count_requests_and_decisions(client):  # noqa: F811
    decide(client, start(client), "APPROVE")
    start(client)
    text = client.get("/metrics").text
    assert 'langgate_requests{status="APPROVED"} 1' in text
    assert 'langgate_requests{status="PENDING"} 1' in text
    assert 'langgate_events_total{event="CREATED"} 2' in text
    assert "langgate_decision_seconds_count 1" in text


def test_tool_span_appears_only_when_approved(client):  # noqa: F811
    rid = start(client)
    spans.clear()
    decide(client, rid, "APPROVE")
    by_name = {s.name: s for s in spans.get_finished_spans()}
    resume, tool = by_name["workflow.resume"], by_name["tool.issue_refund"]
    assert tool.parent.span_id == resume.context.span_id
    assert resume.attributes["langgate.action"] == "APPROVE"

    rid = start(client)
    spans.clear()
    decide(client, rid, "REJECT", reason="no")
    assert "tool.issue_refund" not in {s.name for s in spans.get_finished_spans()}
