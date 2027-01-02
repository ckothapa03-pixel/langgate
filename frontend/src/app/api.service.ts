// Every call to the FastAPI backend lives here.
import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';

export type FieldValue = string | number | boolean | null;

export interface FieldSchema {
  type?: string;
  format?: string;
  $ref?: string;
  anyOf?: FieldSchema[];
  properties?: Record<string, FieldSchema>;
  items?: FieldSchema;
  title?: string;
  description?: string;
  enum?: string[];
}

export interface HitlRequest {
  id: string;
  thread_id: string;
  status: string;
  risk_level: string;
  summary: string;
  version: number;
  tool_name: string;
  created_by?: string | null;
  proposed_args: Record<string, unknown>;
  final_args: Record<string, unknown> | null;
  args_json_schema: {
    properties: Record<string, FieldSchema>;
    $defs?: Record<string, FieldSchema>;
  };
  assigned_role: string | null;
  editable_fields: string[];
  context_snapshot: {
    complaint?: string;
    ai_reason?: string;
    order?: OrderInfo;
    agent?: string;
    agent_reason?: string;
  };
  workflow_name: string;
  decision_reason: string | null;
  decided_by: string | null;
  decided_at: string | null;
  created_at: string;
  sla_deadline: string;
  escalated_at: string | null;
  execution_status: string;
  outcome_source?: string | null; // who says how it ended: service, agent or admin
  retry?: { by: 'admin' | 'automatic' | 'agent' | 'none'; reason: string };
  claimed_by: string | null;
  claim_expires_at: number | null; // seconds since 1970
}

export interface Attempt {
  number: number;
  started_at: string;
  finished_at: string | null;
  outcome: string | null;
  note: string;
}

export interface EmergencyStop {
  enabled: boolean;
  changed_by: string | null;
  changed_at: string | null;
  reason: string;
}

export interface Report {
  created: number;
  executed: number;
  failed: number;
  unknown_now: number;
  exhausted_now: number;
  outcomes: {
    confirmed_by_service: number;
    reported_by_agent: number;
    confirmed_by_admin: number;
    source_not_recorded: number;
    simulated: number;
    failed: number;
    waiting_for_agent: number;
  };
  since: string;
  waiting_now: number;
  escalated_now: number;
  due_soon_now: number;
  by_status: Record<string, number>;
  median_decision_minutes: number | null;
  rejected_percent: number | null;
  approved_refunds: string;
  reviewers: { username: string; decisions: number; median_minutes: number }[];
  per_day: { day: string; created: number }[];
}

export interface OrderInfo {
  customer?: string;
  product?: string;
  amount_paid: number;
  currency: string;
  purchased_on?: string;
  warranty_until?: string;
  in_warranty?: boolean;
}

export interface Agent {
  name: string;
  min_risk: string;
  expires_at: number | null; // seconds since 1970
  tools: string[];
  active: boolean;
  stopped: boolean;
  state: 'active' | 'disabled' | 'expired' | 'stopped'; // what the server would do now
  created_by: string;
  created_at: string;
}

export interface QueueSummary {
  pending: number;
  high_risk_pending: number;
  needs_checking: number;
  closed: number;
  all: number;
}

export interface Session {
  id: string;
  device: string | null;
  ip: string | null;
  created_at: number | null;
  last_seen: number;
  current: boolean;
}

export interface Invitation {
  id: string;
  email: string;
  role: string;
  status: 'pending' | 'expired' | 'revoked';
  resent: boolean;
  invited_by: string | null;
  expires_at: number;
}

export interface Simulation {
  outcome: 'ALLOWED' | 'BLOCKED';
  approver: string | null;
  matched: PolicyRule[];
}

export interface AuditEvent {
  seq_id: number;
  event_type: string;
  actor_id: string;
  reason: string | null;
  ip_address: string | null;
  actor_role: string | null;
  thread_id: string;
  request_id: string;
  record_hash: string;
  created_at: string;
}

export interface Verification {
  valid: boolean;
  records?: number;
  broken_at_seq_id?: number;
}

export interface Checkpoint {
  checkpoint_id: string;
  created_at: string;
  next: string[];
  values: { status?: string; proposed_amount?: number };
  rewindable: boolean;
}

export interface GraphNode {
  id: string;
  state: 'done' | 'paused' | 'pending' | 'rejected';
  text: string | null;
}

export interface Decision {
  action: 'APPROVE' | 'EDIT_AND_APPROVE' | 'REJECT';
  version: number;
  reason: string;
  modified_args?: Record<string, unknown>;
}

export interface UserAccount {
  username: string;
  full_name: string | null;
  role: string;
  active: boolean;
  mfa: boolean;
  sso_linked: boolean;
}

export interface PolicyRule {
  field: string;
  rule: 'max' | 'max_increase_percent' | 'finance_above' | 'admin_above';
  value: number;
  enabled?: boolean;
}

export interface Policy {
  tool_name: string;
  fields: string[];
  rules: PolicyRule[];
}

export interface PolicyVersion {
  version: number;
  tool_name: string;
  rules: PolicyRule[];
  changed_by: string;
  created_at: string;
}

@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);

  attempts(id: string) {
    return this.http.get<Attempt[]>(`/api/v1/requests/${id}/attempts`);
  }

  emergencyStop() {
    return this.http.get<EmergencyStop>('/api/v1/emergency-stop');
  }

  setEmergencyStop(enabled: boolean, reason: string) {
    return this.http.post<EmergencyStop>('/api/v1/emergency-stop', { enabled, reason });
  }

  report(days: number) {
    return this.http.get<Report>('/api/v1/reports', { params: { days } });
  }

  mfaSetup(password: string) {
    return this.http.post<{ secret: string; url: string }>('/api/v1/users/me/mfa/setup', { password });
  }

  agents() {
    return this.http.get<Agent[]>('/api/v1/agents');
  }

  createAgent(name: string) {
    return this.http.post<{ key: string }>('/api/v1/agents', { name });
  }

  newAgentKey(name: string) {
    return this.http.post<{ key: string }>(`/api/v1/agents/${encodeURIComponent(name)}/new-key`, {});
  }

  setAgentRisk(name: string, min_risk: string) {
    return this.http.post(`/api/v1/agents/${encodeURIComponent(name)}/min-risk`, { min_risk });
  }

  setAgentLimits(name: string, limits: { tools?: string[]; expires_in_days?: number | null }) {
    return this.http.put(`/api/v1/agents/${encodeURIComponent(name)}/limits`, limits);
  }

  enableAgent(name: string) {
    return this.http.post(`/api/v1/agents/${encodeURIComponent(name)}/enable`, {});
  }

  stopAgents(names: string[], stop: boolean, reason: string) {
    return this.http.post('/api/v1/agents-emergency', { names, stop, reason });
  }

  request(id: string) {
    return this.http.get<HitlRequest>(`/api/v1/requests/${encodeURIComponent(id)}`);
  }

  profile() {
    return this.http.get<UserAccount>('/api/v1/users/me');
  }

  saveProfile(full_name: string) {
    return this.http.patch<UserAccount>('/api/v1/users/me', { full_name });
  }

  sessions() {
    return this.http.get<Session[]>('/api/v1/users/me/sessions');
  }

  endSession(id: string) {
    return this.http.delete(`/api/v1/users/me/sessions/${id}`);
  }

  saveOrganization(name: string, workspace: string) {
    return this.http.patch('/api/v1/organization', { name, workspace });
  }

  invitations() {
    return this.http.get<Invitation[]>('/api/v1/invitations');
  }

  resendInvitation(id: string) {
    return this.http.post<{ message: string }>(`/api/v1/invitations/${id}/resend`, {});
  }

  revokeInvitation(id: string) {
    return this.http.post(`/api/v1/invitations/${id}/revoke`, {});
  }

  resetLink(username: string) {
    return this.http.post<{ sent: boolean; link: string | null }>(`/api/v1/users/${encodeURIComponent(username)}/reset-link`, {});
  }

  restorePolicy(tool: string, version: number) {
    return this.http.post(`/api/v1/policies/${encodeURIComponent(tool)}/restore`, { version });
  }

  simulate(tool: string, body: { value: number; proposed?: number; rules?: PolicyRule[] }) {
    return this.http.post<Simulation>(`/api/v1/policies/${encodeURIComponent(tool)}/simulate`, body);
  }

  disableAgent(name: string) {
    return this.http.post(`/api/v1/agents/${encodeURIComponent(name)}/disable`, {});
  }

  queueSummary() {
    return this.http.get<QueueSummary>('/api/v1/queue-summary');
  }

  passwordRules() {
    return this.http.get<{ min_length: number; email_required: boolean }>('/api/v1/users/password-rules');
  }

  resolve(id: string, outcome: 'DONE' | 'NOT_DONE' | 'RETRY', reason: string, reference: string) {
    return this.http.post<{ status: string }>(`/api/v1/requests/${id}/resolve`, {
      outcome,
      reason,
      reference,
    });
  }

  policies() {
    return this.http.get<Policy[]>('/api/v1/policies');
  }

  savePolicy(tool: string, rules: PolicyRule[]) {
    return this.http.put(`/api/v1/policies/${encodeURIComponent(tool)}`, { rules });
  }

  organization() {
    return this.http.get<{ name: string; members: number; workspace: string | null; full_name: string | null; built_in_workflows: boolean }>('/api/v1/organization');
  }

  invite(email: string, role: string) {
    return this.http.post<{ message: string }>('/api/v1/invitations', { email, role });
  }

  users() {
    return this.http.get<UserAccount[]>('/api/v1/users');
  }

  createUser(username: string, password: string, role: string) {
    return this.http.post('/api/v1/users', { username, password, role });
  }

  updateUser(username: string, changes: { role?: string; active?: boolean; password?: string; reset_mfa?: boolean; reset_sso?: boolean }) {
    return this.http.patch(`/api/v1/users/${encodeURIComponent(username)}`, changes);
  }

  policyHistory(tool: string) {
    return this.http.get<PolicyVersion[]>(`/api/v1/policies/${encodeURIComponent(tool)}/history`);
  }

  list(state: 'open' | 'investigate' | 'closed' | '', limit: number, filters: Record<string, string>, before = '') {
    const params: Record<string, string | number> = { limit };
    if (state) params['state'] = state;
    if (before) params['before'] = before;
    for (const [key, value] of Object.entries(filters)) {
      if (value) params[key] = value;
    }
    return this.http.get<HitlRequest[]>('/api/v1/requests', { params, observe: 'response' });
  }

  graph(id: string) {
    return this.http.get<{ nodes: GraphNode[] }>(`/api/v1/requests/${id}/graph`);
  }

  auditLogs(params: Record<string, string | number> = {}) {
    return this.http.get<AuditEvent[]>('/api/v1/audit-logs', { params, observe: 'response' });
  }

  verifyAudit() {
    return this.http.get<Verification>('/api/v1/audit-logs/verify');
  }

  auditCsv(filters: Record<string, string> = {}) {
    return this.http.get('/api/v1/audit-logs', { params: { ...filters, format: 'csv' }, responseType: 'blob' });
  }

  history(threadId: string) {
    return this.http.get<Checkpoint[]>(`/api/v1/threads/${threadId}/history`);
  }

  rewind(threadId: string, checkpointId: string, reason: string, amount: number | null) {
    return this.http.post(`/api/v1/threads/${threadId}/rewind`, {
      checkpoint_id: checkpointId,
      reason,
      proposed_amount: amount,
    });
  }

  claim(id: string) {
    return this.http.post(`/api/v1/requests/${id}/claim`, {});
  }

  release(id: string) {
    return this.http.post(`/api/v1/requests/${id}/release`, {});
  }

  startVisit(visit: {
    order_id: string;
    visit_date: string;
    contact_name: string;
    contact_email: string;
    parts: string[];
  }) {
    return this.http.post('/api/v1/workflows/service_visit_v1/runs', visit);
  }

  startRefund(orderId: string, amount: number) {
    return this.http.post('/api/v1/workflows/warranty_refund_v1/runs', {
      order_id: orderId,
      proposed_amount: amount,
    });
  }

  startReplacement(orderId: string, partName: string) {
    return this.http.post('/api/v1/workflows/warranty_replacement_v1/runs', {
      order_id: orderId,
      part_name: partName,
    });
  }

  startFromComplaint(complaint: string, orderId = '') {
    return this.http.post('/api/v1/workflows/warranty_refund_v1/from-complaint',
      { complaint, order_id: orderId || null });
  }

  decide(id: string, decision: Decision, key: string) {
    return this.http.post<{ status: string; result_message: string }>(
      `/api/v1/requests/${id}/decide`,
      decision,
      { headers: { 'Idempotency-Key': key } },
    );
  }
}
