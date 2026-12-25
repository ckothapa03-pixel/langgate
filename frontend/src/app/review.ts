// Builds the review form from the JSON Schema, so no tool needs its own screen.
import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, input, OnInit, output, signal } from '@angular/core';
import { FormControl, FormRecord, ReactiveFormsModule, Validators } from '@angular/forms';
import { ApiService, Decision, FieldSchema, FieldValue, HitlRequest } from './api.service';
import { AuthService } from './auth.service';

@Component({
  selector: 'app-review',
  imports: [ReactiveFormsModule],
  template: `
    <h2>{{ request().summary }}</h2>

    @if (request().context_snapshot.complaint; as complaint) {
      <blockquote>{{ complaint }}</blockquote>
      <p><b>AI reading:</b> {{ request().context_snapshot.ai_reason }} Check it before you approve.</p>
    }

    <form [formGroup]="form">
      @for (field of fields; track field.key) {
        <label>
          <span>{{ field.schema.title ?? field.key }}</span>
          @if (field.schema.enum) {
            <select [formControlName]="field.key">
              @for (option of field.schema.enum; track option) {
                <option [value]="option">{{ option }}</option>
              }
            </select>
          } @else if (field.schema.type === 'boolean') {
            <input type="checkbox" [formControlName]="field.key" />
          } @else if (field.schema.type === 'number' || field.schema.type === 'integer') {
            <input type="number" [formControlName]="field.key" />
          } @else {
            <input type="text" [formControlName]="field.key" />
          }
        </label>
      }
    </form>

    <h3>Before and after</h3>
    <table>
      <tr>
        <th>Field</th>
        <th>Agent proposed</th>
        <th>{{ open() ? 'Your version' : 'Final' }}</th>
      </tr>
      @for (field of fields; track field.key) {
        <tr [class.changed]="changed(field.key)">
          <td>{{ field.schema.title ?? field.key }}</td>
          <td>{{ request().proposed_args[field.key] }}</td>
          <td>{{ ['REJECTED', 'EXPIRED'].includes(request().status) ? 'not executed' : value(field.key) }}</td>
        </tr>
      }
    </table>

    @if (!open()) {
      <p>
        <b>{{ request().status }}</b> by {{ request().decided_by ?? '...' }}
        @if (request().decision_reason) {
          : {{ request().decision_reason }}
        }
      </p>
    } @else {
    <label>
      <span>Reason</span>
      <input
        #reason
        type="text"
        placeholder="Required to edit or reject"
        [disabled]="!auth.canDecide()"
      />
    </label>

    @if (error()) {
      <p class="error">{{ error() }}</p>
    }

    @if (auth.canDecide()) {
      <button [disabled]="busy() || form.invalid" (click)="submit(false, reason.value)">
        {{ hasChanges() ? 'Save changes and approve' : 'Approve' }}
      </button>
      <button class="reject" [disabled]="busy()" (click)="submit(true, reason.value)">Reject</button>
    } @else {
      <p>Your role can view requests but not decide them.</p>
    }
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
  fields: { key: string; schema: FieldSchema }[] = [];

  ngOnInit() {
    const r = this.request();
    this.fields = Object.entries(r.args_json_schema.properties).map(([key, schema]) => ({
      key,
      schema,
    }));
    const shown = r.final_args ?? r.proposed_args;
    for (const { key } of this.fields) {
      const control = new FormControl<FieldValue>(shown[key], Validators.required);
      this.form.addControl(key, control);
      if (!this.open() || !this.auth.canDecide() || !r.editable_fields.includes(key)) control.disable();
    }
  }

  open() {
    return this.request().status === 'PENDING';
  }

  value(key: string) {
    return this.form.controls[key].value;
  }

  changed(key: string) {
    return this.form.controls[key].value !== this.request().proposed_args[key];
  }

  hasChanges() {
    return this.fields.some((f) => this.changed(f.key));
  }

  submit(reject: boolean, reason: string) {
    const edited = !reject && this.hasChanges();
    const decision: Decision = {
      action: reject ? 'REJECT' : edited ? 'EDIT_AND_APPROVE' : 'APPROVE',
      version: this.request().version,
      reason: reason.trim(),
      ...(edited ? { modified_args: this.form.getRawValue() } : {}),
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
            : (detail ?? 'Cannot reach the server. Is uvicorn running?'),
        );
        this.busy.set(false);
      },
    });
  }
}
