import uuid
from datetime import datetime, timezone

from sqlalchemy import false, JSON, Boolean, CheckConstraint, Float, ForeignKey, Integer, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .tenant import DEFAULT, Tenant, org


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Base(DeclarativeBase):
    pass


class HITLRequest(Tenant, Base):
    __tablename__ = "hitl_requests"
    __table_args__ = (
        Index("ix_hitl_requests_status_created", "status", "created_at"),
        UniqueConstraint("org_id", "idempotency_key", name="uq_hitl_requests_org_id_idempotency_key"),
        CheckConstraint("status IN ('PENDING','RESUMING','APPROVED','EDITED','REJECTED',"
                        "'EXPIRED','FAILED','UNKNOWN')", name="ck_hitl_requests_status"),
        CheckConstraint("risk_level IN ('LOW','MEDIUM','HIGH','CRITICAL')",
                        name="ck_hitl_requests_risk"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    thread_id: Mapped[str] = mapped_column(String(128), index=True)
    checkpoint_id: Mapped[str] = mapped_column(String(128))
    workflow_name: Mapped[str] = mapped_column(String(128))
    node_name: Mapped[str] = mapped_column(String(128))
    tool_name: Mapped[str] = mapped_column(String(128))
    risk_level: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(24), index=True, default="PENDING")
    summary: Mapped[str] = mapped_column(Text)
    proposed_args: Mapped[dict] = mapped_column(JSON)
    final_args: Mapped[dict | None] = mapped_column(JSON, default=None)
    args_json_schema: Mapped[dict] = mapped_column(JSON)
    editable_fields: Mapped[list] = mapped_column(JSON)
    context_snapshot: Mapped[dict] = mapped_column(JSON)
    assigned_role: Mapped[str | None] = mapped_column(String(32), default=None)  # migration 0010
    created_by: Mapped[str | None] = mapped_column(String(128), default=None)  # migration 0008
    decided_by: Mapped[str | None] = mapped_column(String(128), default=None)
    decision_reason: Mapped[str | None] = mapped_column(Text, default=None)
    version: Mapped[int] = mapped_column(Integer, default=1)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), default=None)
    policy_version: Mapped[int | None] = mapped_column(Integer, default=None)  # migration 0013
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    decided_at: Mapped[str | None] = mapped_column(String(40), default=None)  # migration 0002
    escalated_at: Mapped[str | None] = mapped_column(String(40), default=None)  # migration 0016
    # Approved is not the same as done (migration 0018): NOT_RUN, RUNNING,
    # WAITING_FOR_AGENT, DONE, FAILED or UNKNOWN.
    # Who says what happened: "service", "agent" or "admin". Empty if nothing did (migration 0026).
    outcome_source: Mapped[str | None] = mapped_column(String(16), default=None)
    execution_status: Mapped[str] = mapped_column(String(24), default="NOT_RUN",
                                                  server_default="NOT_RUN")


class Claim(Tenant, Base):
    """Who is working on a pending request, and until when."""

    __tablename__ = "claims"

    request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("hitl_requests.id", name="fk_claims_request"), primary_key=True)
    claimed_by: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[float] = mapped_column(Float)


class ExecutionJob(Tenant, Base):
    """An approved decision that still has to be carried out or confirmed (migration 0012)."""

    __tablename__ = "execution_jobs"

    request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("hitl_requests.id", name="fk_execution_jobs_request"), primary_key=True)
    decision: Mapped[str] = mapped_column(String(24))  # APPROVE, EDIT_AND_APPROVE or REJECT
    final_args: Mapped[dict] = mapped_column(JSON)
    reviewer: Mapped[str] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    lease_until: Mapped[float] = mapped_column(Float, default=0)
    # Migration 0019. next_try: when to try again by itself. uncertain: it may already have run.
    next_try: Mapped[float | None] = mapped_column(Float, default=None)
    uncertain: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class ExecutionAttempt(Tenant, Base):
    """One try at carrying out an approved action (migration 0018)."""

    __tablename__ = "execution_attempts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("hitl_requests.id", name="fk_execution_attempts_request"), index=True)
    started_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    finished_at: Mapped[str | None] = mapped_column(String(40), default=None)
    outcome: Mapped[str | None] = mapped_column(String(24), default=None)  # DONE, SIMULATED, NOT_DONE, UNKNOWN, EXHAUSTED
    note: Mapped[str] = mapped_column(Text, default="")


class SlaWarning(Tenant, Base):
    """A time limit warning that has been announced (migration 0025)."""

    __tablename__ = "sla_warnings"

    org_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=org, server_default=DEFAULT)
    request_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    threshold: Mapped[str] = mapped_column(String(16), primary_key=True)
    expires_at: Mapped[float] = mapped_column(Float, index=True)  # the request's deadline


class SystemFlag(Tenant, Base):
    """Switches that apply to the whole system, such as the emergency stop (migration 0018)."""

    __tablename__ = "system_flags"

    org_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=org, server_default=DEFAULT)
    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    changed_by: Mapped[str] = mapped_column(String(128))
    changed_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    reason: Mapped[str] = mapped_column(Text, default="")


class OrderLock(Tenant, Base):
    """One refund and one replacement per order (migration 0012)."""

    __tablename__ = "order_locks"

    org_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=org, server_default=DEFAULT)
    tool_name: Mapped[str] = mapped_column(String(128), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("hitl_requests.id", name="fk_order_locks_request"), index=True)


class Policy(Tenant, Base):
    __tablename__ = "policies"

    org_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=org, server_default=DEFAULT)
    tool_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    rules: Mapped[list] = mapped_column(JSON)


class PolicyVersion(Tenant, Base):
    """Every set of rules that was ever in force (migration 0013)."""

    __tablename__ = "policy_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tool_name: Mapped[str] = mapped_column(String(64), index=True)
    rules: Mapped[list] = mapped_column(JSON)
    changed_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class SessionToken(Base):
    """The one refresh token a sign-in may use next (migration 0013)."""

    __tablename__ = "session_tokens"

    sid: Mapped[str] = mapped_column(String(32), primary_key=True)
    current: Mapped[str] = mapped_column(String(32))
    previous: Mapped[str] = mapped_column(String(32))
    rotated_at: Mapped[float] = mapped_column(Float)
    expires_at: Mapped[float] = mapped_column(Float)
    # Shown on the "Active sessions" screen (migration 0023).
    username: Mapped[str | None] = mapped_column(String(128), default=None, index=True)
    version: Mapped[int | None] = mapped_column(Integer, default=None)
    device: Mapped[str | None] = mapped_column(String(256), default=None)
    ip: Mapped[str | None] = mapped_column(String(45), default=None)
    created_at: Mapped[float | None] = mapped_column(Float, default=None)


class Notification(Tenant, Base):
    """An alert waiting to be sent (migration 0013). No URLs or secrets are stored."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(16))  # webhook, teams or email
    payload: Mapped[dict] = mapped_column(JSON)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_try: Mapped[float] = mapped_column(Float, default=0, index=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class AgentKey(Tenant, Base):
    """Another program that may send actions for approval (migration 0015)."""

    __tablename__ = "agent_keys"

    org_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=org, server_default=DEFAULT)
    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)  # never the key itself
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)
    # The agent cannot send an action below this level (migration 0017).
    min_risk: Mapped[str] = mapped_column(String(16), default="HIGH", server_default="HIGH")
    # Migration 0019. Empty means no expiry and every tool.
    key_days: Mapped[int | None] = mapped_column(Integer, default=None)
    expires_at: Mapped[float | None] = mapped_column(Float, default=None)
    tools: Mapped[list | None] = mapped_column(JSON, default=None)
    stopped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # 0023


class AgentAction(Tenant, Base):
    """The agent's own id for an action, so resending it never queues it twice."""

    __tablename__ = "agent_actions"

    org_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=org, server_default=DEFAULT)
    agent: Mapped[str] = mapped_column(String(32), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(128))
    reported: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[float] = mapped_column(Float)
    succeeded: Mapped[bool | None] = mapped_column(Boolean, default=None)  # migration 0018
    reference: Mapped[str | None] = mapped_column(String(128), default=None)  # migration 0018
    # Migration 0024, see submissions.py. Empty on older rows.
    fingerprint: Mapped[str | None] = mapped_column(String(64), default=None)
    payload: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), default=None)
    request_id: Mapped[str | None] = mapped_column(String(36), default=None)
    lease_until: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

class Account(Tenant, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(128), primary_key=True)
    full_name: Mapped[str | None] = mapped_column(String(120), default=None)  # migration 0021
    role: Mapped[str] = mapped_column(String(16))
    password_salt: Mapped[str] = mapped_column(String(32))
    password_hash: Mapped[str] = mapped_column(String(128))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Raised on password reset or disabling, which ends that user's sign-ins.
    session_version: Mapped[int] = mapped_column(Integer, default=1)
    # Two-step login (migration 0016).
    totp_secret: Mapped[str | None] = mapped_column(String(255), default=None)  # see secretbox
    totp_on: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_last_step: Mapped[int | None] = mapped_column(Integer, default=None)
    recovery_codes: Mapped[str | None] = mapped_column(Text, default=None)  # hashes only
    sso_subject: Mapped[str | None] = mapped_column(String(255), default=None)  # migration 0017


class RevokedSession(Base):
    """Sign-ins that were ended by signing out, kept until their tokens expire."""

    __tablename__ = "revoked_sessions"

    sid: Mapped[str] = mapped_column(String(32), primary_key=True)
    expires_at: Mapped[float] = mapped_column(Float)


class AuditLog(Tenant, Base):
    __tablename__ = "audit_logs"

    seq_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(128))  # a username for user events
    thread_id: Mapped[str] = mapped_column(String(128))
    event_type: Mapped[str] = mapped_column(String(32))
    actor_id: Mapped[str] = mapped_column(String(128))
    before_state: Mapped[dict | None] = mapped_column(JSON)
    after_state: Mapped[dict | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(256))
    actor_role: Mapped[str | None] = mapped_column(String(16))
    prev_hash: Mapped[str] = mapped_column(String(64), unique=True)  # blocks chain forks
    record_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(40))


class Organization(Base):
    """One company or team. Its data is invisible to every other (migration 0020)."""

    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    # Onboarding details (migration 0021).
    slug: Mapped[str | None] = mapped_column(String(50), default=None, unique=True, index=True)
    type: Mapped[str | None] = mapped_column(String(40), default=None)
    team_size: Mapped[str | None] = mapped_column(String(20), default=None)
    workspace: Mapped[str | None] = mapped_column(String(80), default=None)
    created_at: Mapped[str] = mapped_column(String(40), default=now_iso)


class Invite(Base):
    """A link sent by email: either to start an organization or to join one. Only its hash is kept."""

    __tablename__ = "invites"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))  # signup or join
    email: Mapped[str] = mapped_column(String(128), index=True)
    data: Mapped[dict] = mapped_column(JSON)
    expires_at: Mapped[float] = mapped_column(Float)
