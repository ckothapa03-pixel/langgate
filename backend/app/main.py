import asyncio
import base64
import csv
import io
import json
import logging
import os
import time
import uuid
from datetime import date
from contextlib import asynccontextmanager
from typing import Literal

from fastapi.middleware.cors import CORSMiddleware
from fastapi import Depends, FastAPI, HTTPException, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func, and_, or_, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from . import actions, audit, filters, auth, claims, events, guardrails, logs, ratelimit, recovery, rls, settings, sla, sso, submissions, telemetry, timetravel
from . import accounts, social, llm, migrate, secretbox, tenant, users
from . import agents, execution, orders, reports, stop
from .redact import redact
from . import policies
from .auth import require
from .db import AuditLog, Claim, ExecutionJob, HITLRequest, OrderLock, now_iso
from .runtime.refund_agent import build_refund_graph


class RunPayload(BaseModel):
    order_id: str = Field(min_length=1)
    proposed_amount: float = Field(gt=0, le=50000)

    @field_validator("proposed_amount")
    @classmethod
    def whole_paise(cls, value):
        if value is not None and not guardrails.whole_paise(value):
            raise ValueError("at most 2 decimal places")
        return value


class ReplacementPayload(BaseModel):
    order_id: str = Field(min_length=1, max_length=64)
    part_name: Literal["battery", "charger", "keyboard", "screen"]
    quantity: int = Field(default=1, ge=1, le=5)


class VisitPayload(BaseModel):
    order_id: str = Field(min_length=1, max_length=64)
    visit_date: date
    contact_name: str = Field(min_length=1, max_length=80)
    contact_email: str = Field(max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    parts: list[str] = Field(default_factory=list, max_length=5)


class ComplaintPayload(BaseModel):
    complaint: str = Field(min_length=10, max_length=2000)
    # Typed by a person when the message alone does not settle which order it is about.
    order_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class DecidePayload(BaseModel):
    action: Literal["APPROVE", "EDIT_AND_APPROVE", "REJECT"]
    version: int
    modified_args: dict | None = None
    reason: str = ""


def as_dict(row) -> dict:
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}


@asynccontextmanager
async def open_checkpointer(database_url: str | None, data_dir: str):
    if not database_url:
        async with AsyncSqliteSaver.from_conn_string(f"{data_dir}/checkpoints.db") as saver:
            yield saver
        return

    # Imported here so SQLite users do not need the PostgreSQL driver.
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    pg_url = database_url.replace("postgresql+psycopg://", "postgresql://")
    async with AsyncPostgresSaver.from_conn_string(pg_url) as saver:
        await saver.setup()  # creates the checkpoint tables if missing
        yield saver


def with_deadline(row) -> dict:
    return {**as_dict(row), "sla_deadline": sla.deadline(row).isoformat()}


def to_csv(rows: list[dict]) -> str:
    def cell(value):
        text = json.dumps(value) if isinstance(value, (dict, list)) else str(value if value is not None else "")
        # Stop Excel from running a reason such as "=HYPERLINK(...)" as a formula.
        return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text

    out = io.StringIO()
    writer = csv.writer(out)
    columns = [c.name for c in AuditLog.__table__.columns]
    writer.writerow(columns)
    writer.writerows([cell(row[c]) for c in columns] for row in rows)
    return out.getvalue()


def make_cursor(row) -> str:
    return base64.urlsafe_b64encode(f"{row.created_at}|{row.id}".encode()).decode()


def read_cursor(cursor: str) -> list[str]:
    try:
        parts = base64.urlsafe_b64decode(cursor).decode().split("|")
    except ValueError:
        parts = []
    if len(parts) != 2:
        raise HTTPException(422, "Invalid cursor")
    return parts


def new_thread_id() -> str:
    return f"thr_{uuid.uuid4().hex[:12]}"


def track_ends(row) -> tuple[tuple[str, str], tuple[str, str]]:
    """What the gate and the last step show: the decision, then what happened to the action."""
    status, action = row.status, row.execution_status
    not_run = ("rejected", "Not run")
    if status == "PENDING":
        return ("paused", "Waiting"), ("pending", "Not yet")
    if status in ("REJECTED", "EXPIRED"):
        return ("rejected", status.title()), not_run
    if action == "NOT_RUN" and status == "FAILED":
        return ("rejected", "Failed"), not_run
    if action == "NOT_RUN" and status == "RESUMING":  # a rejection or expiry being recorded
        return ("paused", "Being recorded"), ("pending", "Not yet")
    # Everything else was approved, whatever happened afterwards.
    ends = {"DONE": ("done", "Done"), "FAILED": ("rejected", "Failed"),
            "UNKNOWN": ("paused", "Not confirmed"), "DEAD_LETTER": not_run,
            "WAITING_FOR_AGENT": ("paused", "Waiting for agent"),
            "SIMULATED": ("paused", "Simulated"),
            "RETRY_SCHEDULED": ("paused", "Will retry"), "RUNNING": ("pending", "Running")}
    approved = "Approved with changes" if status == "EDITED" else "Approved"
    return ("done", approved), ends.get(action, ("pending", "Not yet"))


def create_app(data_dir: str | None = None) -> FastAPI:
    data_dir = data_dir or os.getenv("LANGGATE_DATA", ".")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # PostgreSQL when DATABASE_URL is set (Docker), otherwise local SQLite files.
        settings.check_environment()
        url = os.getenv("DATABASE_URL")
        engine = create_async_engine(url or f"sqlite+aiosqlite:///{data_dir}/langgate.db")
        async with engine.begin() as conn:
            await conn.run_sync(migrate.upgrade)
            step_down = engine.dialect.name == "postgresql" and await conn.run_sync(rls.prepare)
        if engine.dialect.name == "postgresql":
            rls.install(engine, step_down)  # the database checks the organization as well
        async with open_checkpointer(url, data_dir) as saver:
            app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
            with tenant.use(tenant.DEFAULT):
                await settings.prepare_accounts(app.state.sessions)
                await secretbox.upgrade_stored(app.state.sessions)
                await policies.seed(app.state.sessions)
            app.state.graph = build_refund_graph(saver)
            app.state.broker = events.create_broker()
            recovery_task = asyncio.create_task(recovery.run(app.state))
            yield
            recovery_task.cancel()
            await asyncio.gather(recovery_task, return_exceptions=True)
            await app.state.broker.close()
        await engine.dispose()

    logs.setup()
    # No public API explorer on a real deployment.
    hidden = {"docs_url": None, "redoc_url": None, "openapi_url": None}
    app = FastAPI(title="LangGate", lifespan=lifespan,
                  **(hidden if settings.production() else {}))
    app.add_middleware(audit.Caller)
    if origins := settings.cors_origins():
        # Only needed when the web app is served from a different address than the API.
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                           allow_methods=["GET", "POST", "PUT", "PATCH"],
                           allow_headers=["Authorization", "Content-Type", "Idempotency-Key",
                                          "traceparent", "X-Request-ID"],
                           expose_headers=["X-Next-Cursor", "X-Total-Count", "X-Request-ID"])
    app.include_router(auth.router)
    app.include_router(accounts.router)
    app.include_router(social.router)
    app.include_router(sso.router)
    app.include_router(timetravel.router)
    app.include_router(claims.router)
    app.include_router(users.router)
    app.include_router(policies.router)
    app.include_router(execution.router)
    app.include_router(agents.router)
    app.include_router(reports.router)
    app.include_router(stop.router)

    async def check_order(tool_name: str, values: dict) -> dict | None:
        """Stops a request for an order that does not exist or was paid less."""
        if not orders.enabled():
            return None
        order_id = str(values.get("order_id", ""))
        try:
            order = await asyncio.to_thread(orders.lookup, order_id)
        except orders.OrderServiceDown as exc:
            raise HTTPException(503, str(exc))
        errors = orders.problems(order, order_id, values)
        if errors:
            telemetry.counters["guardrail_blocks"] += 1
            raise HTTPException(400, errors)
        return order

    def own_orders_only():
        """These use the installation's order, payment and AI settings."""
        if not tenant.is_default():
            raise HTTPException(403, "Refunds, replacements and visits are not set up for your "
                                     "organization yet. Connect an agent to send actions.")

    async def create_run(state, thread_id: str, inputs: dict, user: str,
                         request_id: str | None = None, reservation: tuple = ()) -> dict:
        if "external" not in inputs:
            own_orders_only()
            tool = ("schedule_visit" if inputs.get("visit") else
                    "send_replacement" if inputs.get("part_name") else "issue_refund")
            if order := await check_order(tool, inputs):
                inputs = {**inputs, "order": order}
        graph, sessions = state.graph, state.sessions

        async def existing() -> HITLRequest | None:
            if not request_id:
                return None
            async with sessions() as db:
                return await db.scalar(select(HITLRequest).where(HITLRequest.id == request_id))

        row = await existing()
        if not row:
            config = {"configurable": {"thread_id": thread_id}}
            snapshot = await graph.aget_state(config)
            # An earlier try may have reached the approval step already: use what it saved.
            if not (snapshot.tasks and snapshot.tasks[0].interrupts):
                with telemetry.span("workflow.start", thread_id, user=user):
                    await graph.ainvoke(inputs, config)
                snapshot = await graph.aget_state(config)
            payload = dict(snapshot.tasks[0].interrupts[0].value)
            payload.pop("gate_version")
            if asked := inputs.get("external"):
                # A checkpoint from an earlier try may hold a lower level than is allowed now.
                payload["risk_level"] = submissions.highest(payload["risk_level"],
                                                            asked["risk_level"])
            row = HITLRequest(id=request_id, thread_id=thread_id,
                              checkpoint_id=snapshot.config["configurable"]["checkpoint_id"],
                              created_by=user, **payload)
            row.assigned_role = guardrails.assigned_role(
                await policies.load(sessions), row.tool_name, row.proposed_args)
            try:
                await submissions.save(state, row, event_type="CREATED", actor=user,
                                       reservation=reservation)
            except IntegrityError:  # another worker saved it first
                row = await existing()
                if not row:
                    raise
            except submissions.LeaseLost:  # a newer worker took over while this one was slow
                row = await existing()
                if not row:
                    raise HTTPException(409, "This action is still being created")
        return {"thread_id": row.thread_id, "request_id": row.id, "status": row.status}

    app.state.create_run = create_run

    @app.post("/api/v1/workflows/warranty_refund_v1/runs", status_code=201)
    async def start_run(body: RunPayload, request: Request,
                        user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN"))):
        return await create_run(request.app.state, new_thread_id(), body.model_dump(), user)

    @app.post("/api/v1/workflows/warranty_replacement_v1/runs", status_code=201)
    async def start_replacement(body: ReplacementPayload, request: Request,
                                user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN"))):
        return await create_run(request.app.state, new_thread_id(), body.model_dump(), user)

    @app.post("/api/v1/workflows/service_visit_v1/runs", status_code=201)
    async def start_visit(body: VisitPayload, request: Request,
                          user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN"))):
        visit = {"order_id": body.order_id, "visit_date": body.visit_date.isoformat(),
                 "contact": {"name": body.contact_name, "email": body.contact_email},
                 "parts": body.parts, "onsite": True}
        return await create_run(request.app.state, new_thread_id(),
                                {"order_id": body.order_id, "visit": visit}, user)

    @app.post("/api/v1/workflows/warranty_refund_v1/from-complaint", status_code=201)
    async def start_from_complaint(body: ComplaintPayload, request: Request,
                                   user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN"))):
        ratelimit.check_ai_limit(user)
        await ratelimit.shared_limit(f"ai:{user}", ratelimit.ai_limit(), ratelimit.WINDOW)
        thread_id = new_thread_id()
        # Personal details are removed before the model sees the text, and never stored.
        complaint = redact(body.complaint)
        own_orders_only()
        proposal = await llm.propose_from_complaint(complaint, thread_id, body.order_id)
        if proposal.action == "replacement":
            chosen = {"part_name": proposal.part_name, "quantity": proposal.quantity}
        else:
            chosen = {"proposed_amount": proposal.refund_amount}
        return await create_run(request.app.state, thread_id, {
            "order_id": proposal.order_id, **chosen,
            "complaint": complaint, "ai_reason": proposal.reason}, user)

    @app.get("/api/v1/requests")
    async def list_requests(request: Request, response: Response, status: str | None = None,
                            risk_level: str | None = None,
                            state: Literal["open", "decided", "investigate", "closed"] | None = None,
                            before: str | None = None, limit: int = 50,
                            q: str | None = None,
                            sort: Literal["newest", "oldest"] = "newest",
                            workflow_name: str | None = None, tool_name: str | None = None,
                            sla_status: Literal["breached", "due_soon"] | None = None,
                            created_from: date | None = None, created_to: date | None = None,
                            assigned_role: str | None = None,
                            execution_status: str | None = None,
                            created_by: str | None = None,
                            user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN", "AUDITOR"))):
        """Newest first unless sort=oldest. `q` searches the summary. Pass the X-Next-Cursor response header back as `before` for more."""
        limit = max(1, min(limit, 200))
        newest = sort == "newest"
        order = (HITLRequest.created_at, HITLRequest.id)
        query = select(HITLRequest).order_by(*(c.desc() if newest else c.asc() for c in order))
        if q and q.strip():
            # autoescape: % and _ typed by the user are ordinary characters.
            query = query.where(HITLRequest.summary.icontains(q.strip(), autoescape=True))
        if workflow_name:
            query = query.where(HITLRequest.workflow_name == workflow_name)
        if assigned_role:
            query = query.where(HITLRequest.assigned_role == assigned_role)
        if tool_name:
            query = query.where(HITLRequest.tool_name == tool_name)
        if sla_status:
            query = query.where(filters.by_time_limit(sla_status))
        query = query.where(*filters.between(HITLRequest.created_at, created_from, created_to))
        if status:
            query = query.where(HITLRequest.status == status)
        if state:
            query = query.where(filters.queue(state))
        if risk_level:  # one level, or several separated by commas
            query = query.where(HITLRequest.risk_level.in_(risk_level.split(",")))
        if execution_status:
            query = query.where(HITLRequest.execution_status == execution_status)
        if created_by:
            query = query.where(HITLRequest.created_by == created_by)
        # Counted before the cursor, so every page reports the same total.
        counting = select(func.count()).select_from(query.order_by(None).subquery())
        if before:
            created_at, request_id = read_cursor(before)
            past = (lambda c, v: c < v) if newest else (lambda c, v: c > v)
            query = query.where(or_(
                past(HITLRequest.created_at, created_at),
                and_(HITLRequest.created_at == created_at, past(HITLRequest.id, request_id))))
        async with request.app.state.sessions() as db:
            rows = list(await db.scalars(query.limit(limit + 1)))  # one extra: is there more?
            response.headers["X-Total-Count"] = str(await db.scalar(counting))
            if len(rows) > limit:
                rows = rows[:limit]
                response.headers["X-Next-Cursor"] = make_cursor(rows[-1])
            active = {c.request_id: c for c in await db.scalars(
                select(Claim).where(Claim.expires_at > time.time()))}
            jobs = set(await db.scalars(select(ExecutionJob.request_id).where(
                ExecutionJob.request_id.in_([r.id for r in rows if r.status == "UNKNOWN"]))))
            return [{**with_deadline(r), "retry": execution.retry_info(r, r.id in jobs),
                     "claimed_by": c.claimed_by if (c := active.get(r.id)) else None,
                     "claim_expires_at": c.expires_at if c else None} for r in rows]

    @app.get("/api/v1/queue-summary")
    async def queue_summary(request: Request,
                            user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN", "AUDITOR"))):
        """Totals for the whole queue, however many rows a screen has loaded."""
        counts = {"pending": [HITLRequest.status == "PENDING"],
                  "high_risk_pending": [HITLRequest.status == "PENDING",
                                        HITLRequest.risk_level.in_(("HIGH", "CRITICAL"))],
                  "needs_checking": [filters.queue("investigate")],
                  "closed": [filters.queue("closed")],
                  "all": []}
        async with request.app.state.sessions() as db:
            return {name: await db.scalar(select(func.count()).select_from(HITLRequest).where(*where))
                    for name, where in counts.items()}

    @app.get("/api/v1/requests/{request_id}")
    async def get_request(request_id: str, request: Request,
                          user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN", "AUDITOR"))):
        async with request.app.state.sessions() as db:
            row = await db.get(HITLRequest, request_id)
            if not row:
                raise HTTPException(404, "Request not found")
            job = await db.get(ExecutionJob, request_id)
        return {**with_deadline(row), "retry": execution.retry_info(row, job is not None)}

    @app.get("/api/v1/requests/{request_id}/graph")
    async def get_request_graph(request_id: str, request: Request,
                                user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN", "AUDITOR"))):
        """The workflow's nodes and edges, with where this run currently is."""
        async with request.app.state.sessions() as db:
            row = await db.get(HITLRequest, request_id)
        if not row:
            raise HTTPException(404, "Request not found")
        graph = request.app.state.graph
        config = {"configurable": {"thread_id": row.thread_id}}
        history = [s async for s in graph.aget_state_history(config)]  # newest first
        visited = {name for snapshot in history for name in snapshot.next}
        gate, end = track_ends(row)

        def node(name: str) -> dict:
            if name == row.node_name:
                return {"id": name, "state": gate[0], "text": gate[1]}
            if name == "__end__":
                return {"id": name, "state": end[0], "text": end[1]}
            return {"id": name, "state": "done" if name in visited else "pending", "text": None}

        drawing = graph.get_graph()
        # Leave out the approval step of the branch this run did not take.
        hidden = {n for n in drawing.nodes if n.endswith("gate_node") and n != row.node_name}
        return {"nodes": [node(n) for n in drawing.nodes if n not in hidden],
                "edges": [{"source": e.source, "target": e.target} for e in drawing.edges
                          if not {e.source, e.target} & hidden]}

    @app.post("/api/v1/requests/{request_id}/decide")
    async def decide(request_id: str, body: DecidePayload, request: Request,
                     idempotency_key: str = Header(..., alias="Idempotency-Key"),
                     user: str = Depends(require("APPROVER", "ADMIN"))):
        graph, sessions = request.app.state.graph, request.app.state.sessions
        async with sessions() as db:
            row = await db.get(HITLRequest, request_id)
        if not row:
            raise HTTPException(404, "Request not found")
        if row.idempotency_key == idempotency_key:  # a retry, if it is the same decision
            if row.status == "RESUMING":
                raise HTTPException(409, "This decision is still being processed")
            wanted = None if body.action == "REJECT" else (
                row.proposed_args if body.action == "APPROVE" else body.modified_args)
            if (row.decided_by, row.decision_reason, row.final_args) != (user, body.reason, wanted):
                raise HTTPException(409, "This Idempotency-Key was used for a different decision")
            snapshot = await graph.aget_state({"configurable": {"thread_id": row.thread_id}})
            return {"request_id": row.id, "status": row.status, "replayed": True,
                    "result_message": snapshot.values.get("result_message", "")}

        if row.status == "PENDING" and sla.overdue(row):
            raise HTTPException(409, "The time limit for this request has passed")
        if body.action != "REJECT" and await stop.active(sessions):  # rejecting is always safe
            raise HTTPException(409, stop.MESSAGE)

        # Validate everything BEFORE locking, so a bad edit leaves the item PENDING.
        if body.action != "APPROVE" and not body.reason.strip():
            raise HTTPException(422, "A reason is required")
        if body.action == "EDIT_AND_APPROVE":
            if not body.modified_args:
                raise HTTPException(422, "modified_args is required")
            final = body.modified_args
        else:
            if body.modified_args is not None:
                raise HTTPException(422, "modified_args is only allowed with EDIT_AND_APPROVE")
            final = row.proposed_args
        if body.action != "REJECT" and settings.second_person_required():
            # The whole thread, so reopening a request does not get round the rule.
            async with sessions() as db:
                own = await db.scalar(select(HITLRequest.id).where(
                    HITLRequest.thread_id == row.thread_id, HITLRequest.created_by == user).limit(1))
            if own:
                raise HTTPException(403, "You created this request, so someone else must approve it")
        if body.action != "REJECT":  # limits apply to plain approvals too
            current, versions = await policies.load_versioned(sessions)
            errors = guardrails.check(current, row.tool_name,
                                      row.args_json_schema, row.editable_fields,
                                      row.proposed_args, final)
            if errors:
                telemetry.counters["guardrail_blocks"] += 1
                raise HTTPException(400, errors)
            if row.workflow_name != "external_action_v1":
                await check_order(row.tool_name, final)  # it may have changed while waiting
            message = guardrails.role_needed(current, row.tool_name, final, request.state.role)
            if message:
                raise HTTPException(403, message)

        event = execution.EVENTS[body.action]
        # Which rules this decision was checked against. A rejection is not checked.
        rules_version = None if body.action == "REJECT" else versions.get(row.tool_name)
        # The status change, the job, the order lock and the audit record are saved together,
        # before anything can run.
        async with audit.transaction(sessions) as db:
            try:
                result = await db.execute(
                    update(HITLRequest)
                    .where(HITLRequest.id == request_id, HITLRequest.status == "PENDING",
                           HITLRequest.version == body.version,
                           ~claims.held_by_someone_else(request_id, user))
                    .values(status="RESUMING", version=HITLRequest.version + 1,
                            execution_status="NOT_RUN" if body.action == "REJECT" else "RUNNING",
                            idempotency_key=idempotency_key, policy_version=rules_version))
            except IntegrityError:  # the key is unique within an organization
                raise HTTPException(409, "This Idempotency-Key was used for a different request")
            if result.rowcount != 1:
                raise HTTPException(409, "Already processed, claimed by someone else, or out of date")
            db.add(ExecutionJob(request_id=request_id, decision=body.action, final_args=final,
                                reviewer=user, reason=body.reason))
            order = str(final.get("order_id", ""))
            if (body.action != "REJECT" and order and row.tool_name in execution.ONCE_PER_ORDER
                    and not execution.repeats_allowed()):
                db.add(OrderLock(tool_name=row.tool_name, order_id=order, request_id=request_id))
                try:
                    await db.flush()
                except IntegrityError:
                    raise HTTPException(409, f"Order {order} already has an approved "
                                             f"{row.tool_name.replace('_', ' ')}")
            seq = await audit.add(db, request_id=request_id, thread_id=row.thread_id,
                                  event_type=event, actor_id=user,
                                  before_state=row.proposed_args,
                                  after_state=None if body.action == "REJECT" else final,
                                  reason=body.reason)
            await db.commit()
        await events.publish(request.app.state.broker, "REQUEST_UPDATED", request_id)

        try:
            output = await execution.run(request.app.state, request_id)
        except execution.Unconfirmed as exc:
            if exc.status == "ERROR":
                raise HTTPException(500, "Graph resume failed")
            raise HTTPException(502, str(exc))
        if output is None:
            raise HTTPException(409, "Another server is already carrying this out")
        logging.getLogger("langgate.decisions").info(
            "%s %s by %s", request_id, event, user, extra={"thread_id": row.thread_id})
        return {"request_id": request_id, "thread_id": row.thread_id, "status": event,
                "graph_execution_status": output["status"],
                "result_message": output["result_message"], "audit_seq_id": seq}

    @app.get("/api/v1/events/stream")
    async def stream(request: Request, authorization: str = Header(""),
                     user: str = Depends(require("OPERATOR", "APPROVER", "ADMIN", "AUDITOR"))):
        # End the stream when the access token expires; the browser then reconnects.
        token = authorization.split(" ", 1)[1]
        ends_at = time.time() + auth.seconds_left(token)
        mine = tenant.current.get()

        async def generate():
            async with request.app.state.broker.subscribe() as receive:
                yield ": connected\n\n"
                while (left := ends_at - time.time()) > 0:
                    event = await receive(min(15, left))
                    try:  # disabled, signed out or password reset since connecting
                        await auth.read_token(request, token, "access")
                    except HTTPException:
                        break
                    # A comment line keeps idle connections open.
                    news = events.for_organization(event, mine)
                    yield f"data: {json.dumps(news)}\n\n" if news else ": ping\n\n"

        return StreamingResponse(generate(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/v1/audit-logs")
    async def audit_logs(request: Request, thread_id: str | None = None,
                         format: Literal["json", "csv"] = "json",
                         actor_id: str | None = None, event_type: str | None = None,
                         start: date | None = Query(None, alias="from"),
                         end: date | None = Query(None, alias="to"),
                         limit: int | None = Query(None, ge=1, le=500),
                         offset: int = Query(0, ge=0),
                         order: Literal["asc", "desc"] = "asc",
                         response: Response = None,
                         user: str = Depends(require("ADMIN", "AUDITOR"))):
        query = select(AuditLog).order_by(
            AuditLog.seq_id.desc() if order == "desc" else AuditLog.seq_id)
        if thread_id:
            query = query.where(AuditLog.thread_id == thread_id)
        if actor_id:
            query = query.where(AuditLog.actor_id == actor_id)
        if event_type:
            query = query.where(AuditLog.event_type == event_type)
        query = query.where(*filters.between(AuditLog.created_at, start, end))
        async with request.app.state.sessions() as db:
            total = await db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
            if limit and format == "json":  # an export is always the whole filtered set
                query = query.limit(limit).offset(offset)
            rows = [as_dict(r) for r in await db.scalars(query)]
        response.headers["X-Total-Count"] = str(total)
        if format == "csv":
            return Response(to_csv(rows), media_type="text/csv", headers={
                "Content-Disposition": 'attachment; filename="audit-log.csv"'})
        return rows

    @app.get("/api/v1/audit-logs/verify")
    async def verify_audit(request: Request, user: str = Depends(require("ADMIN", "AUDITOR"))):
        return await audit.verify(request.app.state.sessions)

    # For Docker and load balancers. Like /metrics, nginx does not expose these.
    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/ready")
    async def ready(request: Request):
        try:
            async with request.app.state.sessions() as db:
                await db.execute(select(1))
        except Exception:
            raise HTTPException(503, "Database is not reachable")
        return {"status": "ready"}

    # Counts only, no order data. nginx proxies /api/ alone, so the web app does not expose it.
    @app.get("/metrics")
    async def metrics(request: Request):
        return Response(await telemetry.metrics_text(request.app.state.sessions),
                        media_type="text/plain; version=0.0.4")

    telemetry.setup_tracing(app)
    return app


app = create_app()
