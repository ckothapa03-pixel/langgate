// Every call to the FastAPI backend lives here.
import { HttpClient, HttpHeaders } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';

export type FieldValue = string | number | boolean | null;

export interface FieldSchema {
  type?: string;
  title?: string;
  description?: string;
  enum?: string[];
}

export interface HitlRequest {
  id: string;
  status: string;
  risk_level: string;
  summary: string;
  version: number;
  proposed_args: Record<string, FieldValue>;
  final_args: Record<string, FieldValue> | null;
  args_json_schema: { properties: Record<string, FieldSchema> };
  editable_fields: string[];
  decision_reason: string | null;
}

export interface Decision {
  action: 'APPROVE' | 'EDIT_AND_APPROVE' | 'REJECT';
  version: number;
  reason: string;
  modified_args?: Record<string, FieldValue>;
}

@Injectable({ providedIn: 'root' })
export class ApiService {
  private http = inject(HttpClient);

  // Development login only; the backend trusts these headers until JWT is added.
  private headers = new HttpHeaders({ 'X-User': 'chaitu', 'X-Role': 'APPROVER' });

  list() {
    return this.http.get<HitlRequest[]>('/api/v1/requests', { headers: this.headers });
  }

  startDemo(orderId: string, amount: number) {
    return this.http.post(
      '/api/v1/workflows/warranty_refund_v1/runs',
      { order_id: orderId, proposed_amount: amount },
      { headers: this.headers },
    );
  }

  decide(id: string, decision: Decision, key: string) {
    return this.http.post<{ status: string; result_message: string }>(
      `/api/v1/requests/${id}/decide`,
      decision,
      { headers: this.headers.set('Idempotency-Key', key) },
    );
  }
}
