// The page: side menu, the queue, and the request being reviewed.
import { DatePipe } from '@angular/common';
import { Component, computed, DestroyRef, effect, inject, signal, untracked } from '@angular/core';
import { Router, RouterOutlet } from '@angular/router';
import { EMPTY, expand, forkJoin, reduce } from 'rxjs';
import { Agents } from './agents';
import { ApiService, EmergencyStop, HitlRequest } from './api.service';
import { AuditLog } from './audit-log';
import { AuthService } from './auth.service';
import { EventsService } from './events.service';
import { executionLabel } from './execution-state';
import { GraphView } from './graph-view';
import { History } from './history';
import { NewRequest } from './new-request';
import { Password } from './password';
import { QueueFilters } from './queue-filters';
import { Policies } from './policies';
import { Reports } from './reports';
import { Resolve } from './resolve';
import { Review } from './review';
import { Users } from './users';

@Component({
  selector: 'app-root',
  imports: [DatePipe, Review, RouterOutlet, GraphView, AuditLog, History, Users, Policies, Password, QueueFilters, Resolve, NewRequest, Agents, Reports],
  template: `
    @if (auth.user(); as user) {
    <div class="shell">
      <nav class="rail" aria-label="Main">
        <div class="brand"><span class="badge" aria-hidden="true">L</span>LangGate</div>
        <button [class.on]="view() === 'queue'" (click)="view.set('queue')">Queue</button>
        @if (auth.canDecide() || auth.canAudit()) {
          <button [class.on]="view() === 'reports'" (click)="view.set('reports')">Reports</button>
        }
        @if (auth.canAudit()) {
          <button [class.on]="view() === 'audit'" (click)="view.set('audit')">Audit log</button>
        }
        @if (user.role === 'ADMIN') {
          <button [class.on]="view() === 'users'" (click)="view.set('users')">Users</button>
          <button [class.on]="view() === 'policies'" (click)="view.set('policies')">Policies</button>
          <button [class.on]="view() === 'agents'" (click)="view.set('agents')">Agents</button>
        }
        <div class="who">
          <b>{{ user.username }}</b>
          @if (organization(); as org) {
            <small>{{ org.name }}{{ org.workspace ? ' / ' + org.workspace : '' }}</small>
          }
          <small>{{ roleName(user.role) }}</small>
          <button (click)="view.set('password')">Account security</button>
          <button (click)="signOut()">Sign out</button>
        </div>
      </nav>

      <div class="work">
        @if (stop(); as s) {
          @if (s.enabled) {
            <p class="halt" role="alert">
              <b>Emergency stop is on.</b> Nothing can be approved or run.
              Turned on by {{ s.changed_by }}: {{ s.reason }}
            </p>
          }
        }
        @if (message()) {
          <p [class]="failed() ? 'alert' : 'message'" role="status">{{ message() }}</p>
        }

        @if (user.mfa_needed) {
          <app-password />
        } @else if (view() === 'reports' && (auth.canDecide() || auth.canAudit())) {
          <app-reports />
        } @else if (view() === 'audit' && auth.canAudit()) {
          <app-audit-log />
        } @else if (view() === 'password') {
          <app-password />
        } @else if (view() === 'users' && user.role === 'ADMIN') {
          <app-users />
        } @else if (view() === 'policies' && user.role === 'ADMIN') {
          <app-policies />
        } @else if (view() === 'agents' && user.role === 'ADMIN') {
          <app-agents (stopChanged)="refresh()" />
        } @else {
          <header class="bar">
            <div>
              <h1>Approval queue</h1>
              <p>
                <b class="num">{{ pending().length }}{{ morePending() ? '+' : '' }}</b> pending,
                <b class="num stop">{{ urgent() }}</b> of them high risk,
                <b class="num amber">{{ unknown().length }}</b> to check
              </p>
            </div>
            @if (auth.canStart() && organization()?.built_in_workflows) {
              <button class="primary" (click)="creating.set(!creating())">
                {{ creating() ? 'Close' : 'New request' }}
              </button>
            }
          </header>

          @if (creating() && auth.canStart()) {
            <app-new-request (created)="created()" />
          }

          <main>
            <div class="queue">
              <app-queue-filters (changed)="applyFilters($event)" />

              @if (unknown().length) {
                <h2>Needs checking</h2>
                @for (r of unknown(); track r.id) {
                  <button class="item UNKNOWN" [class.active]="selected()?.id === r.id" (click)="selected.set(r)">
                    <b>{{ r.summary }}</b>
                    <small>Outcome not confirmed</small>
                  </button>
                }
              }

              @if (retrying().length) {
                <h2>Waiting to retry</h2>
                @for (r of retrying(); track r.id) {
                  <button class="item UNKNOWN" [class.active]="selected()?.id === r.id" (click)="selected.set(r)">
                    <b>{{ r.summary }}</b>
                    <small>Nothing was sent. It will be tried again.</small>
                  </button>
                }
              }

              <h2>Waiting for a decision</h2>
              @for (r of pending(); track r.id) {
                <button class="item" [class]="'item ' + r.risk_level" [class.active]="selected()?.id === r.id" (click)="selected.set(r)">
                  <b>{{ r.summary }}</b>
                  <small>
                    <span class="risk">{{ r.risk_level }}</span>
                    <span class="timer">{{ timeLeft(r) }}</span>
                    @if (r.escalated_at) {
                      <span class="late">escalated</span>
                    }
                    @if (claimer(r); as who) {
                      <span>claimed by {{ who }}</span>
                    }
                  </small>
                </button>
              } @empty {
                <p class="empty">{{ filtered() ? 'No waiting request matches.' : 'Nothing is waiting.' }}</p>
              }
              @if (morePending()) {
                <button (click)="showMorePending()">Show more pending</button>
              }

              <h2>Recently decided</h2>
              @for (r of decided(); track r.id) {
                <button class="item done" [class.active]="selected()?.id === r.id" (click)="selected.set(r)">
                  <b>{{ r.summary }}</b>
                  <small>
                    <span class="status" [class]="'status ' + r.status">{{ r.status }}</span>
                    <span>{{ r.decided_at | date: 'dd MMM, HH:mm' }}</span>
                    @if (r.status === 'APPROVED' || r.status === 'EDITED') {
                      <span>{{ actionState(r.execution_status) }}</span>
                    }
                  </small>
                </button>
              } @empty {
                <p class="empty">No decisions yet.</p>
              }
              @if (moreDecided()) {
                <button (click)="showMore()">Show more</button>
              }
            </div>

            <section class="detail">
              @if (stale()) {
                <p class="error">This request is no longer pending.</p>
              }
              <!-- tracking by id gives each request a fresh form -->
              @for (r of selected() ? [current(selected()!)] : []; track r.id + r.execution_status) {
                @if (statusOf(r) === 'PENDING' && auth.canDecide()) {
                  <p class="claim">
                    @if (claimer(r); as who) {
                      Claimed by <b>{{ who }}</b>
                      @if (who === auth.user()?.username || auth.user()?.role === 'ADMIN') {
                        <button (click)="release(r)">Release</button>
                      }
                    } @else {
                      <button (click)="claim(r)">Claim so others wait</button>
                    }
                  </p>
                }
                <app-graph [requestId]="r.id" [status]="statusOf(r) + r.execution_status" />
                @if (statusOf(r) === 'UNKNOWN' && auth.user()?.role === 'ADMIN') {
                  <app-resolve [request]="r" (done)="finished($event)" />
                }
                @if (r.execution_status === 'RETRY_SCHEDULED' && auth.user()?.role === 'ADMIN') {
                  <app-resolve [request]="r" [waiting]="true" (done)="finished($event)" />
                }
                <app-review [request]="r" (done)="finished($event)" />
                @if (r.status !== 'PENDING' && (auth.canDecide() || auth.canAudit())) {
                  <app-history [request]="r" (reopened)="reopened($event)" />
                }
              } @empty {
                <div class="idle">
                  <span class="boom" aria-hidden="true"></span>
                  <h2>Choose a request to review</h2>
                  <p>Nothing runs until a person lets it through.</p>
                </div>
              }
            </section>
          </main>
        }
      </div>
    </div>
    } @else {
      <router-outlet />
    }
  `,
})
export class App {
  private api = inject(ApiService);
  readonly auth = inject(AuthService);

  private readonly all = signal<HitlRequest[]>([]);
  readonly retrying = computed(() =>
    this.all().filter((r) => r.status === 'RESUMING' && r.execution_status === 'RETRY_SCHEDULED'),
  );
  readonly pending = computed(() => this.all().filter((r) => r.status === 'PENDING'));
  readonly decided = computed(() =>
    this.all().filter((r) => !['PENDING', 'RESUMING', 'UNKNOWN'].includes(r.status)),
  );
  readonly unknown = signal<HitlRequest[]>([]);
  readonly stop = signal<EmergencyStop | null>(null);
  readonly actionState = executionLabel;
  readonly creating = signal(false);
  readonly organization = signal<{ name: string; workspace: string | null; built_in_workflows: boolean } | null>(null);
  readonly urgent = computed(
    () => this.pending().filter((r) => ['HIGH', 'CRITICAL'].includes(r.risk_level)).length,
  );
  private readonly filters = signal<Record<string, string>>({});
  readonly filtered = computed(() =>
    Object.entries(this.filters()).some(([key, value]) => key !== 'sort' && value),
  );
  readonly morePending = signal(false);
  readonly moreDecided = signal(false);
  private decidedLimit = 8;
  private pendingPages = 1; // pages of 200
  private latest = 0; // so a slow, older answer never replaces a newer one
  readonly selected = signal<HitlRequest | null>(null);
  readonly message = signal('');
  readonly failed = signal(false); // true shows the message in red
  readonly view = signal<'queue' | 'audit' | 'users' | 'policies' | 'password' | 'agents' | 'reports'>('queue');
  private readonly now = signal(Date.now());

  private events = inject(EventsService);
  private username = computed(() => this.auth.user()?.username);

  // True when the open request was decided elsewhere.
  readonly stale = computed(() => {
    const open = this.selected();
    return open?.status === 'PENDING' && this.statusOf(open) !== 'PENDING';
  });

  constructor() {
    // An emailed link opens the confirm or invitation screen, even in a signed-in browser.
    if (/^\/(verify|join|reset)$/.test(location.pathname) && location.hash) this.auth.logout();
    else this.auth.restore(); // stay signed in after a page reload
    const clock = setInterval(() => this.now.set(Date.now()), 1000);
    inject(DestroyRef).onDestroy(() => clearInterval(clock));
    const router = inject(Router);
    effect(() => {
      // Signed in: leave the address of whichever signed-out page was open.
      if (this.username()) untracked(() => router.navigateByUrl('/', { replaceUrl: true }));
    });
    effect((onCleanup) => {
      // Nothing to listen to until two-step login is set up.
      if (this.username() && !this.auth.user()?.mfa_needed) {
        untracked(() =>
          this.api.organization().subscribe({ next: (o) => this.organization.set(o), error: () => {} }),
        );
        onCleanup(untracked(() => this.events.listen(() => this.refresh())));
      }
    });
  }

  timeLeft(request: HitlRequest) {
    const seconds = Math.floor((Date.parse(request.sla_deadline) - this.now()) / 1000);
    if (seconds <= 0) return 'Time limit passed';
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    return hours ? `${hours}h ${minutes}m left` : `${minutes}m ${seconds % 60}s left`;
  }

  // The current claimer, ignoring claims that have run out.
  claimer(request: HitlRequest) {
    const live = this.all().find((r) => r.id === request.id);
    return live?.claim_expires_at && live.claim_expires_at * 1000 > this.now()
      ? live.claimed_by
      : null;
  }

  claim(request: HitlRequest) {
    this.api.claim(request.id).subscribe({
      next: () => this.refresh(),
      error: () => this.fail('Could not claim it. Someone else may have it.'),
    });
  }

  release(request: HitlRequest) {
    this.api.release(request.id).subscribe({
      next: () => this.refresh(),
      error: () => this.fail('Could not release it.'),
    });
  }

  private notify(text: string) {
    this.failed.set(false);
    this.message.set(text);
  }

  private fail(text: string) {
    this.failed.set(true);
    this.message.set(text);
  }

  // The open request, updated once the action itself moves on (an agent reports back).
  current(open: HitlRequest) {
    const live = this.all().find((r) => r.id === open.id);
    return live && live.status === open.status ? live : open;
  }

  statusOf(request: HitlRequest) {
    return this.all().find((r) => r.id === request.id)?.status ?? request.status;
  }

  signOut() {
    this.auth.logout();
    this.view.set('queue');
    this.creating.set(false);
    this.selected.set(null);
    this.all.set([]);
    this.unknown.set([]);
    this.stop.set(null);
    this.organization.set(null);
    this.notify('');
  }

  refresh() {
    if (!this.auth.user()) return;
    // Fetched separately, so decided requests never push pending ones off the list.
    const mine = ++this.latest;
    if (!this.auth.user()?.mfa_needed) {
      this.api.emergencyStop().subscribe({ next: (s) => this.stop.set(s), error: () => {} });
    }
    forkJoin({
      open: this.openPages(),
      // Time limits only apply to pending requests, and decided ones stay newest first.
      done: this.api.list('decided', this.decidedLimit, {
        ...this.filters(),
        sla_status: '',
        sort: 'newest',
      }),
      unknown: this.api.unknown(),
    }).subscribe({
      next: ({ open, done, unknown }) => {
        if (mine !== this.latest) return;
        this.unknown.set(unknown);
        // Listed once: an unknown request may also be among the recently decided.
        const rest = (done.body ?? []).filter((r) => r.status !== 'UNKNOWN');
        this.all.set([...open.items, ...rest, ...unknown]);
        this.morePending.set(open.more);
        this.moreDecided.set(done.headers.has('X-Next-Cursor') && this.decidedLimit < 200);
      },
      error: () => this.fail('Cannot reach the server. Check your connection and try again.'),
    });
  }

  // Follows the server's cursor for as many pages as have been asked for.
  private openPages() {
    const filters = this.filters();
    return this.api.list('open', 200, filters).pipe(
      expand((response, index) => {
        const next = response.headers.get('X-Next-Cursor');
        return next && index + 1 < this.pendingPages
          ? this.api.list('open', 200, filters, next)
          : EMPTY;
      }),
      reduce(
        (all, response) => ({
          items: [...all.items, ...(response.body ?? [])],
          more: response.headers.has('X-Next-Cursor'),
        }),
        { items: [] as HitlRequest[], more: false },
      ),
    );
  }

  showMorePending() {
    this.pendingPages++;
    this.refresh();
  }

  applyFilters(filters: Record<string, string>) {
    this.pendingPages = 1;
    this.filters.set(filters);
    this.selected.set(null);
    this.refresh();
  }

  showMore() {
    this.decidedLimit = Math.min(this.decidedLimit + 20, 200);
    this.refresh();
  }

  created() {
    this.creating.set(false);
    this.notify('Request created. It is waiting for approval.');
    this.refresh();
  }

  roleName(role: string) {
    const name = role.replace(/_/g, ' ').toLowerCase();
    return name.charAt(0).toUpperCase() + name.slice(1);
  }

  reopened(text: string) {
    this.notify(text);
    this.selected.set(null);
    this.refresh();
  }

  finished(result: string) {
    this.notify(`Done: ${result}`);
    this.selected.set(null);
    this.refresh();
  }
}
