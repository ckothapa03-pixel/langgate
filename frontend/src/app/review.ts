// Builds the review form from the JSON Schema, so no tool needs its own screen.
import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, input, OnInit, output, signal } from '@angular/core';
import { FormControl, FormRecord, ReactiveFormsModule, Validators } from '@angular/forms';
import { ApiService, Attempt, Decision, FieldValue, HitlRequest } from './api.service';
import { AuthService } from './auth.service';
import { executionLabel } from './execution-state';
import { Icon } from './ui/icon';
import { assemble, Field, fieldsOf, fromControl, read, toControl } from './schema-fields';

@Component({
  selector: 'app-review',
  imports: [ReactiveFormsModule, DatePipe, Icon],
  template: `
    <div class="sheet">
      <section class="facts" aria-labelledby="facts-h">
        <div class="bar">
          <h2 id="facts-h">Details</h2>
          @if (open() && auth.canDecide()) {
            <button class="link" [attr.aria-pressed]="editing()" (click)="toggleEdit()"><app-icon name="edit" />{{ editing() ? 'Done editing' : 'Edit' }}</button>
          }
        </div>

        @if (!editing() && rawText() === null) {
          <dl class="table" aria-label="Values">
            @for (field of fields; track field.key) {
              <div><dt>{{ field.label }}</dt><dd>{{ display(field) }}</dd></div>
            }
          </dl>
        }

        @if (editing()) {
          <label class="rawswitch">
            <span>Edit as JSON</span>
            <input #raw type="checkbox" [checked]="rawText() !== null" (change)="toggleRaw(raw.checked)" />
          </label>
        }
        @if (rawText() !== null) {
          <textarea #json rows="10" aria-label="Values as JSON" [value]="rawText()" [readOnly]="!open() || !auth.canDecide()" (input)="rawText.set(json.value)"></textarea>
        }

        <form class="fields" [formGroup]="form" [hidden]="!editing() || rawText() !== null">
          @for (field of fields; track field.key) {
            <label>
              <span>{{ field.label }}@if (form.controls[field.key].disabled) { <i class="lock">locked</i> }</span>
              @switch (field.kind) {
                @case ('select') {
                  <select [formControlName]="field.key">
                    @for (option of field.options; track option) {
                      <option [value]="option">{{ option }}</option>
                    }
                  </select>
                }
                @case ('boolean') {
                  <input type="checkbox" [formControlName]="field.key" />
                }
                @case ('number') {
                  <input type="number" [formControlName]="field.key" />
                }
                @case ('date') {
                  <input type="date" [formControlName]="field.key" />
                }
                @default {
                  <input type="text" [formControlName]="field.key" [placeholder]="field.kind === 'list' ? 'Separate with commas' : ''" />
                }
              }
            </label>
          }
        </form>

        @if (request().context_snapshot.order; as order) {
          <dl class="table" aria-label="Order details">
            @if (order.customer) {
              <div><dt>Customer</dt><dd>{{ order.customer }}</dd></div>
            }
            @if (order.product) {
              <div><dt>Product</dt><dd>{{ order.product }}</dd></div>
            }
            <div><dt>Paid</dt><dd>{{ order.currency }} {{ order.amount_paid.toFixed(2) }}</dd></div>
            @if (order.warranty_until) {
              <div [class.out]="!order.in_warranty">
                <dt>Warranty</dt>
                <dd>{{ order.in_warranty ? 'Valid until' : 'Ended on' }} {{ order.warranty_until }}</dd>
              </div>
            }
          </dl>
        }

        <dl class="table" aria-label="Request record">
          <div><dt>Received</dt><dd>{{ request().created_at | date: 'dd MMM, HH:mm' }}</dd></div>
          @if (!open()) {
            <div><dt>Status</dt><dd><span class="pill" [class]="'pill ' + request().status">{{ statusName() }}</span></dd></div>
            @if (request().decided_at) {
              <div><dt>Decided</dt><dd>{{ request().decided_at | date: 'dd MMM, HH:mm' }}</dd></div>
              <div><dt>Decided by</dt><dd>{{ request().decided_by === 'SYSTEM' ? 'The system' : request().decided_by }}</dd></div>
            }
            @if (request().decision_reason) {
              <div><dt>Reason</dt><dd>{{ request().decision_reason }}</dd></div>
            }
            <div><dt>Action</dt><dd class="execution" [class]="'execution ' + request().execution_status">{{ label(request().execution_status, request().outcome_source) }}</dd></div>
          }
        </dl>
      </section>

      <section class="why-panel" aria-labelledby="why-h">
        <h2 id="why-h"><app-icon name="shield" />Reason for review</h2>
        <p>
          {{ request().risk_level.toLowerCase() }} risk actions wait for a person.
          @if (request().assigned_role; as role) {
            This one is assigned to the {{ role.replace('_', ' ').toLowerCase() }} role.
          }
        </p>
        @if (auth.canAudit()) {
          <p><a [href]="'#/audit/' + request().thread_id">View audit trail</a></p>
        }
        @if (share(); as s) {
          <div class="gauge" role="img" [attr.aria-label]="s.text">
            <span><i [style.width.%]="s.percent"></i></span>
            <b>{{ s.text }}</b>
          </div>
        }
        @if (request().context_snapshot.complaint; as complaint) {
          <blockquote>{{ complaint }}</blockquote>
          <p class="why"><b>Why the assistant proposed this.</b> {{ request().context_snapshot.ai_reason }} Check it before you approve.</p>
        } @else if (request().context_snapshot.agent) {
          <p class="why"><b>Sent by {{ request().context_snapshot.agent }}.</b> {{ sentence(request().context_snapshot.agent_reason) }}</p>
        } @else if (!request().context_snapshot.order) {
          <p class="why">This order was not checked: no order system is connected.</p>
        }

        @if (open()) {
          <label class="note">
            <span>Decision note</span>
            <textarea #reason rows="4" placeholder="Required to edit or reject" [disabled]="!auth.canDecide()"></textarea>
          </label>
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          <div class="verdict">
            <p><app-icon name="lock" />Nothing has been sent yet.</p>
            @if (auth.canDecide()) {
              <button class="reject" [disabled]="busy()" (click)="submit(true, reason.value)">Reject</button>
              <button class="primary approve" [disabled]="busy() || (rawText() === null && form.invalid)" (click)="submit(false, reason.value)">
                {{ rawText() === null && hasChanges() ? 'Save changes and approve' : 'Approve' }}
              </button>
            } @else {
              <p>Your role can view requests but not decide them.</p>
            }
          </div>
        }
      </section>
    </div>

    @if (rawText() === null && hasChanges() && !stopped()) {
      <h3>Before and after</h3>
      <table>
        <tr><th>Field</th><th>Agent proposed</th><th>{{ open() ? 'Your version' : 'Final' }}</th></tr>
        @for (field of fields; track field.key) {
          <tr [class.changed]="changed(field)"><td>{{ field.label }}</td><td>{{ proposed(field) }}</td><td>{{ value(field.key) }}</td></tr>
        }
      </table>
    }

    @if (!open() && attempts().length) {
      <h3>Execution attempts</h3>
      <table>
        <tr><th>Try</th><th>Started</th><th>Result</th><th>Details</th></tr>
        @for (a of attempts(); track a.number) {
          <tr><td>{{ a.number }}</td><td>{{ a.started_at | date: 'dd MMM, HH:mm:ss' }}</td><td>{{ outcome(a.outcome) }}</td><td>{{ a.note }}</td></tr>
        }
      </table>
    }
  `,
})
export class Review implements OnInit {
  readonly request = input.required<HitlRequest>();
  readonly done = output<string>();

  private api = inject(ApiService);
  readonly auth = inject(AuthService);
  private key = crypto.randomUUID(); // reused if the same decision is retried
  private lastBody = '';

  readonly busy = signal(false);
  readonly error = signal('');
  readonly form = new FormRecord<FormControl<FieldValue>>({});
  fields: Field[] = [];
  readonly attempts = signal<Attempt[]>([]);
  readonly label = executionLabel;
  readonly rawText = signal<string | null>(null); // null while the form is in use

  ngOnInit() {
    const r = this.request();
    if (!this.open()) {
      this.api.attempts(r.id).subscribe({ next: (a) => this.attempts.set(a), error: () => {} });
    }
    this.fields = fieldsOf(r.args_json_schema);
    const shown = r.final_args ?? r.proposed_args;
    for (const field of this.fields) {
      const control = new FormControl<FieldValue>(
        toControl(read(shown, field), field.kind),
        field.kind === 'list' ? [] : Validators.required,
      );
      this.form.addControl(field.key, control);
      if (!this.open() || !this.auth.canDecide() || !r.editable_fields.includes(field.path[0])) {
        control.disable();
      }
    }
  }

  readonly editing = signal(false);

  // Leaving edit mode keeps what was changed; "Before and after" lists it.
  toggleEdit() {
    this.editing.set(!this.editing());
    if (!this.editing()) this.rawText.set(null);
  }

  // How much of what was paid is being refunded. Shown only when both numbers are known.
  share(): { percent: number; text: string } | null {
    const order = this.request().context_snapshot.order;
    const amount = Number((this.request().final_args ?? this.request().proposed_args)['refund_amount']);
    if (!order?.amount_paid || !(amount > 0)) return null;
    return {
      percent: Math.min(100, (100 * amount) / order.amount_paid),
      text: `${order.currency} ${amount.toFixed(2)} of ${order.amount_paid.toFixed(2)} paid`,
    };
  }

  statusName() {
    const names: Record<string, string> = {
      RESUMING: 'Approved, not carried out yet', APPROVED: 'Approved', EDITED: 'Approved with changes',
      REJECTED: 'Rejected', EXPIRED: 'Expired', FAILED: 'Failed', UNKNOWN: 'Not confirmed',
    };
    if (this.request().execution_status === 'DEAD_LETTER') return 'Approved, gave up';
    return names[this.request().status] ?? this.request().status;
  }

  stopped() {
    return ['REJECTED', 'EXPIRED'].includes(this.request().status);
  }

  sentence(text?: string) {
    const t = (text ?? '').trim();
    return !t || /[.!?]$/.test(t) ? t : t + '.';
  }

  // A closed request is a record, so it reads as text and not as a form.
  display(field: Field): string {
    const v = this.value(field.key);
    if (typeof v === 'boolean') return v ? 'Yes' : 'No';
    if (field.key.includes('amount') && !field.key.includes('minor') && v !== null && v !== '') {
      return Number(v).toFixed(2);
    }
    return Array.isArray(v) ? v.join(', ') : String(v ?? '');
  }

  outcome(value: string | null) {
    const names: Record<string, string> = {
      DONE: 'Done', SIMULATED: 'Simulated', NOT_DONE: 'Not done', UNKNOWN: 'Not confirmed', EXHAUSTED: 'Not sent, gave up',
    };
    return value ? (names[value] ?? value) : 'Running';
  }

  open() {
    return this.request().status === 'PENDING';
  }

  value(key: string) {
    return this.form.controls[key].value;
  }

  proposed(field: Field) {
    return toControl(read(this.request().proposed_args, field), field.kind);
  }

  changed(field: Field) {
    const now = fromControl(this.form.controls[field.key].value, field.kind);
    return JSON.stringify(now) !== JSON.stringify(read(this.request().proposed_args, field));
  }

  hasChanges() {
    return this.fields.some((field) => this.changed(field));
  }

  // Switching back to the form drops what was typed as JSON.
  toggleRaw(on: boolean) {
    this.rawText.set(on ? JSON.stringify(this.current(), null, 2) : null);
  }

  private current() {
    return assemble(this.fields, this.form.getRawValue() as Record<string, FieldValue>);
  }

  // What would be sent, or null if the JSON typed by hand cannot be read.
  private edits(): { args: Record<string, unknown>; changed: boolean } | null {
    const text = this.rawText();
    if (text === null) return { args: this.current(), changed: this.hasChanges() };
    try {
      const args = JSON.parse(text) as Record<string, unknown>;
      const before = assemble(
        this.fields,
        Object.fromEntries(this.fields.map((f) => [f.key, this.proposed(f)])),
      );
      return { args, changed: JSON.stringify(args) !== JSON.stringify(before) };
    } catch {
      return null;
    }
  }

  submit(reject: boolean, reason: string) {
    const edits = reject ? { args: {}, changed: false } : this.edits();
    if (!edits) {
      this.error.set('That is not valid JSON.');
      return;
    }
    const edited = edits.changed;
    const decision: Decision = {
      action: reject ? 'REJECT' : edited ? 'EDIT_AND_APPROVE' : 'APPROVE',
      version: this.request().version,
      reason: reason.trim(),
      ...(edited ? { modified_args: edits.args } : {}),
    };
    if (decision.action !== 'APPROVE' && !decision.reason) {
      this.error.set('Please enter a reason.');
      return;
    }

    const body = JSON.stringify(decision);
    if (this.lastBody && body !== this.lastBody) this.key = crypto.randomUUID();
    this.lastBody = body;

    this.busy.set(true);
    this.error.set('');
    this.api.decide(this.request().id, decision, this.key).subscribe({
      next: (res) => this.done.emit(`${res.status}: ${res.result_message}`),
      error: (err: HttpErrorResponse) => {
        const detail = err.error?.detail;
        this.error.set(
          Array.isArray(detail)
            ? detail.map((d) => `${d.field ?? ''} ${d.error ?? d.msg}`).join('; ')
            : (detail ?? 'Cannot reach the server. Check your connection and try again.'),
        );
        this.busy.set(false);
      },
    });
  }
}
