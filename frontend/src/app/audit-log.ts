// Audit history for admins and auditors. Only the records scroll; the controls stay put.
import { DatePipe } from '@angular/common';
import { Component, computed, inject, OnInit, signal } from '@angular/core';
import { ApiService, AuditEvent, Verification } from './api.service';
import { Nav } from './nav';

const PAGE = 50;

@Component({
  selector: 'app-audit-log',
  imports: [DatePipe],
  template: `
    <header class="heading"><h1>Audit log</h1></header>
    <div class="toolbar">
      <button class="only-narrow" [attr.aria-expanded]="showFilters()" (click)="showFilters.set(!showFilters())">
        Filters{{ active() ? ' (' + active() + ' on)' : '' }}
      </button>
      <span class="filters" [class.open]="showFilters()">
        <input #who type="text" placeholder="User" aria-label="User" (change)="filter('actor_id', who.value)" />
        <input #from type="date" title="From (UTC)" aria-label="From date (UTC)" (change)="filter('from', from.value)" />
        <input #to type="date" title="To (UTC)" aria-label="To date (UTC)" (change)="filter('to', to.value)" />
        @if (thread()) {
          <button (click)="nav.go('audit')">Request {{ thread().slice(0, 12) }} ×</button>
        }
      </span>
      <button (click)="load()">Refresh</button>
      <button (click)="verify()">Verify hash chain</button>
      <button (click)="download()">Export CSV</button>
    </div>

    @if (error()) {
      <p class="error" role="alert">{{ error() }}</p>
    }
    @if (result(); as check) {
      <p [class]="check.valid ? 'message' : 'error'" role="status">
        {{
          check.valid
            ? 'Chain is intact: ' + check.records + ' records checked (the whole chain on this server, not only the rows shown).'
            : 'Tampering detected at record ' + check.broken_at_seq_id + '.'
        }}
      </p>
    }

    <div class="grid-scroll records" tabindex="0" aria-label="Audit records">
      <table>
        <thead>
          <tr><th>#</th><th>Time</th><th>Event</th><th>User</th><th>Role</th><th>IP address</th><th>Reason</th><th>Hash</th></tr>
        </thead>
        <tbody>
          @for (e of events(); track e.seq_id) {
            <tr>
              <td>{{ e.seq_id }}</td>
              <td>{{ e.created_at | date: 'd MMM, HH:mm:ss' }}</td>
              <td>{{ e.event_type }}</td>
              <td>{{ e.actor_id }}</td>
              <td>{{ e.actor_role }}</td>
              <td>{{ e.ip_address }}</td>
              <td class="reason">{{ e.reason }}</td>
              <td><code [title]="e.record_hash">{{ e.record_hash.slice(0, 10) }}</code></td>
            </tr>
          } @empty {
            <tr><td colspan="8">{{ loading() ? 'Loading…' : 'No events match.' }}</td></tr>
          }
        </tbody>
      </table>
    </div>
    <div class="pager">
      <button [disabled]="page() === 0" (click)="turn(-1)">Newer</button>
      <span>{{ total() }} records, page {{ page() + 1 }} of {{ pages() }}</span>
      <button [disabled]="page() + 1 >= pages()" (click)="turn(1)">Older</button>
    </div>
  `,
})
export class AuditLog implements OnInit {
  private api = inject(ApiService);
  readonly nav = inject(Nav);
  readonly thread = computed(() => this.nav.path()[1] ?? '');
  readonly events = signal<AuditEvent[]>([]);
  readonly result = signal<Verification | null>(null);
  readonly error = signal('');
  readonly loading = signal(true);
  readonly total = signal(0);
  readonly page = signal(0);
  readonly showFilters = signal(false);
  readonly active = signal(0);
  readonly pages = computed(() => Math.max(1, Math.ceil(this.total() / PAGE)));
  private params: Record<string, string> = {};

  ngOnInit() {
    this.load();
    addEventListener('hashchange', this.moved);
  }

  ngOnDestroy() {
    removeEventListener('hashchange', this.moved);
  }

  private moved = () => {
    if (this.nav.path()[0] !== 'audit') return;
    this.page.set(0);
    this.load();
  };

  filter(key: string, value: string) {
    const next = { ...this.params, [key]: value.trim() };
    this.params = Object.fromEntries(Object.entries(next).filter(([, v]) => v));
    this.active.set(Object.keys(this.params).length);
    this.page.set(0);
    this.load();
  }

  turn(by: number) {
    this.page.set(this.page() + by);
    this.load();
  }

  // The same filters for the table and the export.
  private query(): Record<string, string> {
    return this.thread() ? { ...this.params, thread_id: this.thread() } : { ...this.params };
  }

  private failed = () => {
    this.loading.set(false);
    this.error.set('Could not reach the server.');
  };

  load() {
    this.error.set('');
    this.result.set(null);
    this.api.auditLogs({ ...this.query(), order: 'desc', limit: PAGE, offset: this.page() * PAGE }).subscribe({
      next: (r) => {
        this.loading.set(false);
        this.events.set(r.body ?? []);
        this.total.set(Number(r.headers.get('X-Total-Count') ?? r.body?.length ?? 0));
      },
      error: this.failed,
    });
  }

  verify() {
    this.api.verifyAudit().subscribe({ next: (r) => this.result.set(r), error: this.failed });
  }

  download() {
    this.api.auditCsv(this.query()).subscribe({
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
