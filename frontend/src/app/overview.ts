// The first screen: how many actions are at each gate, then what needs doing.
import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { Agent, ApiService, EmergencyStop, HitlRequest, QueueSummary, Report } from './api.service';
import { AuthService } from './auth.service';
import { RequestRows } from './request-rows';
import { GateKind, GateMark } from './ui/gates';

export interface Drill {
  tab: 'open' | 'attention' | 'decided' | 'all';
  filters: Record<string, string>;
}

const RISK: Record<string, number> = { CRITICAL: 3, HIGH: 2, MEDIUM: 1, LOW: 0 };

@Component({
  selector: 'app-overview',
  imports: [GateMark, RequestRows],
  template: `
    <header class="bar">
      <h1>Overview</h1>
      <select aria-label="Period" #period (change)="days.set(+period.value)">
        <option value="1">Today (UTC)</option>
        <option value="7">Last 7 days</option>
        <option value="30">Last 30 days</option>
      </select>
    </header>
    @if (error()) {
      <p class="error" role="alert">{{ error() }} <button class="link" (click)="load()">Try again</button></p>
    }

    <div class="gates-row">
      @for (gate of gates(); track gate.kind) {
        <button [class.hot]="gate.kind === 'review'" [disabled]="gate.value === '–'" (click)="drill.emit(gate.to)">
          <app-gate-mark [kind]="gate.kind" />
          <span><b>{{ gate.value }}</b><span>{{ gate.label }}</span><small>{{ gate.when }}</small></span>
        </button>
      }
    </div>

    <div class="bar">
      <h2>Awaiting review</h2>
      <button class="link" (click)="drill.emit({ tab: 'open', filters: {} })">View all {{ summary()?.pending ?? total() }}</button>
    </div>
    <app-rows [rows]="next()" [now]="now()" [left]="left()" [claimer]="claimer()" empty="Nothing is waiting. Nothing runs until a person lets it through." (open)="openRequest.emit($event)" />

    @if (report(); as r) {
      <dl class="facts-strip">
        <div><dt>High risk waiting</dt><dd><button class="link" (click)="drill.emit({ tab: 'open', filters: { risk_level: 'HIGH,CRITICAL' } })">{{ summary()?.high_risk_pending ?? 0 }}</button></dd></div>
        <div><dt title="In the last quarter of the time limit, 15 minutes at most">Due soon</dt><dd><button class="link" (click)="drill.emit({ tab: 'open', filters: { sla_status: 'due_soon' } })">{{ r.due_soon_now }}</button></dd></div>
        <div><dt>Failed actions</dt><dd><button class="link" (click)="drill.emit({ tab: 'all', filters: { execution_status: 'FAILED', created_from: r.since } })">{{ r.failed }}</button></dd></div>
        <div><dt>Outcome unknown</dt><dd><button class="link" (click)="drill.emit({ tab: 'attention', filters: { execution_status: 'UNKNOWN' } })">{{ r.unknown_now }}</button></dd></div>
        <div><dt>Gave up retrying</dt><dd><button class="link" (click)="drill.emit({ tab: 'attention', filters: { execution_status: 'DEAD_LETTER' } })">{{ r.exhausted_now }}</button></dd></div>
        @if (r.outcomes.simulated) {
          <div><dt title="No ACTION_URL was set, so nothing was sent">Simulated</dt><dd><button class="link" (click)="drill.emit({ tab: 'all', filters: { execution_status: 'SIMULATED', created_from: r.since } })">{{ r.outcomes.simulated }}</button></dd></div>
        }
        <div><dt>Approved / rejected</dt><dd><button class="link" (click)="drill.emit({ tab: 'decided', filters: { created_from: r.since } })">{{ approved() }} / {{ r.by_status['REJECTED'] || 0 }}</button></dd></div>
        <div><dt>Typical time to decide</dt><dd>{{ r.median_decision_minutes === null ? '–' : r.median_decision_minutes + ' min' }}</dd></div>
        @if (agents(); as list) {
          <div><dt>Active agents</dt><dd><a href="#/agents/all">{{ active() }} of {{ list.length }}</a></dd></div>
          <div><dt>Emergency stop</dt><dd><a href="#/agents/emergency">{{ stop()?.enabled ? 'On' : 'Off' }}</a></dd></div>
        }
      </dl>
    }

    @if (lately().length) {
      <h2>Recent decisions</h2>
      <app-rows [rows]="lately()" [done]="true" (open)="openRequest.emit($event)" />
    }
  `,
})
export class Overview {
  private api = inject(ApiService);
  private auth = inject(AuthService);
  readonly pending = input.required<HitlRequest[]>();
  readonly recent = input.required<HitlRequest[]>();
  readonly total = input.required<number>();
  readonly now = input(Date.now());
  readonly left = input<(r: HitlRequest) => string>(() => '');
  readonly claimer = input<(r: HitlRequest) => string | null>(() => null);
  readonly stop = input<EmergencyStop | null>(null);
  readonly openRequest = output<HitlRequest>();
  readonly drill = output<Drill>();

  readonly days = signal(1);
  readonly report = signal<Report | null>(null);
  readonly summary = signal<QueueSummary | null>(null);
  // Read here without the queue's filters, which must not change what the overview shows.
  private readonly waiting = signal<HitlRequest[]>([]);
  private readonly lately = signal<HitlRequest[]>([]);
  readonly agents = signal<Agent[] | null>(null);
  readonly error = signal('');
  readonly active = computed(() => this.agents()?.filter((a) => a.state === 'active').length ?? 0);
  readonly approved = computed(() => (this.report()?.by_status['APPROVED'] ?? 0) + (this.report()?.by_status['EDITED'] ?? 0));
  // Escalated first, then by risk, then the longest waiting.
  readonly next = computed(() =>
    [...this.waiting()]
      .sort(
        (a, b) =>
          Number(!!b.escalated_at) - Number(!!a.escalated_at) ||
          RISK[b.risk_level] - RISK[a.risk_level] ||
          a.created_at.localeCompare(b.created_at),
      )
      .slice(0, 8),
  );
  readonly gates = computed(() => {
    const r = this.report();
    const period = this.days() === 1 ? 'today' : `last ${this.days()} days`;
    const since: Record<string, string> = r ? { created_from: r.since } : {};
    const gate = (kind: GateKind, value: string, label: string, when: string, to: Drill) => ({ kind, value, label, when, to });
    return [
      gate('propose', r ? String(r.created) : '–', 'Proposed', period, { tab: 'all', filters: since }),
      gate('review', String(this.summary()?.pending ?? this.total()), 'Awaiting review', 'right now', { tab: 'open', filters: {} }),
      gate('execute', r ? String(r.executed) : '–', 'Executed', 'proposed ' + period, { tab: 'all', filters: { ...since, execution_status: 'DONE' } }),
    ];
  });

  constructor() {
    // Counts are read again whenever the lists change, so both stay in step.
    effect(() => {
      this.days();
      this.pending();
      this.recent();
      untracked(() => this.load());
    });
  }

  load() {
    this.api.queueSummary().subscribe({ next: (c) => this.summary.set(c), error: () => {} });
    this.api.list('open', 200, { sort: 'oldest' }).subscribe({
      next: (r) => this.waiting.set((r.body ?? []).filter((x) => x.status === 'PENDING')),
      error: () => {},
    });
    this.api.list('closed', 5, {}).subscribe({ next: (r) => this.lately.set(r.body ?? []), error: () => {} });
    this.api.report(this.days()).subscribe({
      next: (r) => {
        this.report.set(r);
        this.error.set('');
      },
      error: () => this.error.set('Could not load the numbers.'),
    });
    if (this.auth.user()?.role === 'ADMIN') {
      this.api.agents().subscribe({ next: (a) => this.agents.set(a), error: () => {} });
    }
  }
}
