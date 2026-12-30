// Audit history for admins and auditors.
import { DatePipe } from '@angular/common';
import { Component, inject, OnInit, signal } from '@angular/core';
import { ApiService, AuditEvent, Verification } from './api.service';

@Component({
  selector: 'app-audit-log',
  imports: [DatePipe],
  template: `
    <section>
      <h2>Audit log</h2>
      <div class="toolbar">
        <input #who type="text" placeholder="User" aria-label="User" (change)="filter('actor_id', who.value)" />
        <input #from type="date" title="From (UTC)" aria-label="From date (UTC)" (change)="filter('from', from.value)" />
        <input #to type="date" title="To (UTC)" aria-label="To date (UTC)" (change)="filter('to', to.value)" />
        <button (click)="load()">Refresh</button>
        <button (click)="verify()">Verify hash chain</button>
        <button (click)="download()">Export CSV</button>
      </div>

      @if (error()) {
        <p class="error">{{ error() }}</p>
      }
      @if (result(); as check) {
        <p [class]="check.valid ? 'message' : 'error'">
          {{
            check.valid
              ? 'Chain is intact: ' + check.records + ' records checked.'
              : 'Tampering detected at record ' + check.broken_at_seq_id + '.'
          }}
        </p>
      }

      <table>
        <tr>
          <th>#</th>
          <th>Time</th>
          <th>Event</th>
          <th>User</th>
          <th>Role</th>
          <th>IP address</th>
          <th>Reason</th>
          <th>Hash</th>
        </tr>
        @for (e of events(); track e.seq_id) {
          <tr>
            <td>{{ e.seq_id }}</td>
            <td>{{ e.created_at | date: 'd MMM, HH:mm:ss' }}</td>
            <td>{{ e.event_type }}</td>
            <td>{{ e.actor_id }}</td>
            <td>{{ e.actor_role }}</td>
            <td>{{ e.ip_address }}</td>
            <td>{{ e.reason }}</td>
            <td><code [title]="e.record_hash">{{ e.record_hash.slice(0, 10) }}</code></td>
          </tr>
        } @empty {
          <tr>
            <td colspan="8">No events yet.</td>
          </tr>
        }
      </table>
    </section>
  `,
})
export class AuditLog implements OnInit {
  private api = inject(ApiService);
  readonly events = signal<AuditEvent[]>([]);
  readonly result = signal<Verification | null>(null);
  readonly error = signal('');

  ngOnInit() {
    this.load();
  }

  private params: Record<string, string> = {};

  filter(key: string, value: string) {
    const next = { ...this.params, [key]: value.trim() };
    this.params = Object.fromEntries(Object.entries(next).filter(([, v]) => v));
    this.load();
  }

  private failed = () => this.error.set('Could not reach the server.');

  load() {
    this.error.set('');
    this.result.set(null);
    this.api.auditLogs(this.params).subscribe({
      next: (events) => this.events.set([...events].reverse()), // newest first
      error: this.failed,
    });
  }

  verify() {
    this.api.verifyAudit().subscribe({ next: (r) => this.result.set(r), error: this.failed });
  }

  download() {
    this.api.auditCsv().subscribe({
      next: (blob) => {
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = 'audit-log.csv';
        link.click();
        URL.revokeObjectURL(link.href);
      },
      error: this.failed,
    });
  }
}
