// The page: side menu, the queue, and the request being reviewed.
import { Component, computed, DestroyRef, effect, ElementRef, inject, signal, untracked, viewChild } from '@angular/core';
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
import { Overview } from './overview';
import { askedBy, ago, RequestRows } from './request-rows';
import { Icon } from './ui/icon';
import { Logo } from './ui/logo';
import { NewRequest } from './new-request';
import { Password } from './password';
import { QueueFilters } from './queue-filters';
import { Policies } from './policies';
import { Reports } from './reports';
import { Resolve } from './resolve';
import { Review } from './review';
import { Users } from './users';

type View = 'overview' | 'queue' | 'audit' | 'users' | 'policies' | 'password' | 'agents' | 'reports';

@Component({
  selector: 'app-root',
  imports: [Review, RouterOutlet, GraphView, AuditLog, History, Users, Policies, Password, QueueFilters, Resolve, NewRequest, Agents, Reports, Overview, RequestRows, Icon, Logo],
  host: { '(document:keydown)': 'shortcut($event)' },
  template: `
    @if (auth.user(); as user) {
    <div class="shell">
      <aside class="rail">
        <app-logo />
        @if (organization(); as org) {
          <div class="org"><b aria-hidden="true">{{ initials(org.name) }}</b><span>{{ org.name }}</span></div>
        }
        <nav aria-label="Main">
          @for (item of nav(); track item.id) {
            <button [class.on]="view() === item.id" [class.apart]="item.apart" [attr.aria-current]="view() === item.id ? 'page' : null" (click)="show(item.id)">
              <app-icon [name]="item.icon" /><span>{{ item.name }}</span>
              @if (item.id === 'queue' && pending().length) {
                <em class="count">{{ pending().length }}{{ morePending() ? '+' : '' }}</em>
              }
            </button>
          }
        </nav>
        <details class="who" #menu>
          <summary>
            <b class="avatar" aria-hidden="true">{{ initials(organization()?.full_name || user.username) }}</b>
            <span><strong>{{ organization()?.full_name || user.username }}</strong><small>{{ roleName(user.role) }}</small></span>
            <app-icon name="chevron" />
          </summary>
          <div>
            <button (click)="menu.open = false; show('password')">Account security</button>
            <button (click)="signOut()">Sign out</button>
          </div>
        </details>
      </aside>

      <div class="work">
        <header class="topbar">
          <p class="crumbs">
            @if (organization(); as org) {
              {{ org.name }}{{ org.workspace ? ' / ' + org.workspace : '' }}
            }
          </p>
          <div class="find">
            <app-icon name="search" />
            <input #find type="search" aria-label="Find a page or request" placeholder="Search" [value]="query()" (input)="query.set(find.value)" (keydown.escape)="query.set('')" />
            <kbd aria-hidden="true">Ctrl K</kbd>
            @if (query().trim()) {
              <div class="drop">
                @for (hit of hits(); track hit.id) {
                  <button (click)="pick(hit)"><b>{{ hit.name }}</b><small>{{ hit.kind }}</small></button>
                } @empty {
                  <p>Nothing loaded matches. Try the search on Approvals.</p>
                }
              </div>
            }
          </div>
          <details class="bell" #bell>
            <summary [attr.aria-label]="'Alerts: ' + alerts().length"><app-icon name="bell" />
              @if (alerts().length) {
                <i></i>
              }
            </summary>
            <div class="drop">
              @for (r of alerts(); track r.id) {
                <button (click)="bell.open = false; openRequest(r)"><b>{{ r.summary }}</b><small>{{ alertText(r) }}</small></button>
              } @empty {
                <p>Nothing needs attention.</p>
              }
            </div>
          </details>
        </header>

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

        <div class="page">
        @if (user.mfa_needed) {
          <app-password />
        } @else if (view() === 'reports' && seesNumbers()) {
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
        } @else if (selected(); as open) {
          <p class="trail"><button (click)="selected.set(null)">Approvals</button><span>/</span>Request #{{ open.id.slice(0, 8) }}</p>
          @if (stale()) {
            <p class="error">This request is no longer pending.</p>
          }
          <!-- tracking by id gives each request a fresh form -->
          @for (r of [current(open)]; track r.id + r.execution_status) {
            <header class="subject">
              <h1>{{ r.summary }}</h1>
              <span class="risk" [class]="'risk ' + r.risk_level">
                <app-icon [name]="r.risk_level === 'LOW' ? 'low' : r.risk_level === 'MEDIUM' ? 'medium' : 'high'" />{{ r.risk_level.toLowerCase() }} risk
              </span>
              <p>Requested by {{ by(r) }}, {{ age(r.created_at, now()) }} ago</p>
              @if (statusOf(r) === 'PENDING' && auth.canDecide()) {
                <p class="claim">
                  @if (claimer(r); as who) {
                    Claimed by <b>{{ who }}</b>
                    @if (who === user.username || user.role === 'ADMIN') {
                      <button (click)="release(r)">Release</button>
                    }
                  } @else {
                    <button (click)="claim(r)">Claim so others wait</button>
                  }
                </p>
              }
            </header>
            <app-graph [requestId]="r.id" [status]="statusOf(r) + r.execution_status" />
            @if (statusOf(r) === 'UNKNOWN' && user.role === 'ADMIN') {
              <app-resolve [request]="r" (done)="finished($event)" />
            }
            @if (r.execution_status === 'RETRY_SCHEDULED' && user.role === 'ADMIN') {
              <app-resolve [request]="r" [waiting]="true" (done)="finished($event)" />
            }
            <app-review [request]="r" (done)="finished($event)" />
            @if (r.status !== 'PENDING' && (auth.canDecide() || auth.canAudit())) {
              <app-history [request]="r" (reopened)="reopened($event)" />
            }
          }
        } @else {
          @if (view() === 'overview' && seesNumbers()) {
            <app-overview [waiting]="pending().length" />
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
          }

          @if (view() === 'overview' && seesNumbers()) {
            <div class="bar">
              <h2>Awaiting review</h2>
              <button class="link" (click)="show('queue')">View all <app-icon name="arrow" /></button>
            </div>
            <app-rows [rows]="pending().slice(0, 5)" [now]="now()" [left]="left" [claimer]="claimedBy" empty="Nothing is waiting. Nothing runs until a person lets it through." (open)="openRequest($event)" />
          } @else {
            <app-queue-filters (changed)="applyFilters($event)" />
            @if (unknown().length) {
              <h2>Needs checking</h2>
              <app-rows [rows]="unknown()" note="Outcome not confirmed" (open)="openRequest($event)" />
            }
            @if (retrying().length) {
              <h2>Waiting to retry</h2>
              <app-rows [rows]="retrying()" note="Nothing was sent. It will be tried again." (open)="openRequest($event)" />
            }
            <h2>Waiting for a decision</h2>
            <app-rows [rows]="pending()" [now]="now()" [left]="left" [claimer]="claimedBy" [empty]="filtered() ? 'No waiting request matches.' : 'Nothing is waiting.'" (open)="openRequest($event)" />
            @if (morePending()) {
              <button (click)="showMorePending()">Show more pending</button>
            }
            <h2>Recently decided</h2>
            <app-rows [rows]="decided()" [done]="true" empty="No decisions yet." (open)="openRequest($event)" />
            @if (moreDecided()) {
              <button (click)="showMore()">Show more</button>
            }
          }
        }
        </div>
      </div>
    </div>
    } @else {
      <router-outlet />
    }
  `,
})
export class App {
  private api = inject(ApiService);
  private router = inject(Router);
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
  readonly organization = signal<{ name: string; workspace: string | null; full_name: string | null; built_in_workflows: boolean } | null>(null);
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
  readonly view = signal<View>('overview');
  readonly query = signal('');
  private readonly find = viewChild<ElementRef<HTMLInputElement>>('find');
  readonly now = signal(Date.now());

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
    const router = this.router;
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

  readonly by = askedBy;
  readonly age = ago;
  readonly left = (r: HitlRequest) => this.timeLeft(r);
  readonly claimedBy = (r: HitlRequest) => this.claimer(r);
  readonly seesNumbers = computed(() => this.auth.canDecide() || this.auth.canAudit());

  // Only the pages this role may open. The server enforces the same rules.
  readonly nav = computed(() => {
    const admin = this.auth.user()?.role === 'ADMIN';
    const items: { id: View; name: string; icon: string; show: boolean; apart?: boolean }[] = [
      { id: 'overview', name: 'Overview', icon: 'home', show: this.seesNumbers() },
      { id: 'queue', name: 'Approvals', icon: 'check', show: true },
      { id: 'agents', name: 'Agents', icon: 'layers', show: admin },
      { id: 'policies', name: 'Policies', icon: 'shield', show: admin },
      { id: 'audit', name: 'Audit log', icon: 'log', show: this.auth.canAudit() },
      { id: 'users', name: 'Team', icon: 'team', show: admin, apart: true },
      { id: 'reports', name: 'Reports', icon: 'chart', show: this.seesNumbers(), apart: !admin },
      { id: 'password', name: 'Settings', icon: 'gear', show: true },
    ];
    return items.filter((i) => i.show);
  });

  readonly hits = computed(() => {
    const q = this.query().trim().toLowerCase();
    const pages = this.nav().map((n) => ({ id: n.id as string, name: n.name, kind: 'Page', request: null as HitlRequest | null }));
    const requests = this.all().map((r) => ({ id: r.id, name: r.summary, kind: 'Request', request: r as HitlRequest | null }));
    return [...pages, ...requests].filter((h) => h.name.toLowerCase().includes(q)).slice(0, 8);
  });

  readonly alerts = computed(() =>
    [...this.unknown(), ...this.pending().filter((r) => r.escalated_at || r.risk_level === 'CRITICAL')].slice(0, 8),
  );

  alertText(r: HitlRequest) {
    if (r.status === 'UNKNOWN') return 'Outcome not confirmed';
    return r.escalated_at ? 'Escalated: still waiting' : 'Critical risk';
  }

  show(view: View) {
    this.view.set(view);
    this.message.set('');
    this.selected.set(null);
  }

  openRequest(r: HitlRequest) {
    this.view.set('queue');
    this.selected.set(r);
    this.message.set('');
    scrollTo(0, 0);
  }

  pick(hit: { id: string; request: HitlRequest | null }) {
    this.query.set('');
    if (hit.request) this.openRequest(hit.request);
    else this.show(hit.id as View);
  }

  shortcut(event: KeyboardEvent) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      this.find()?.nativeElement.focus();
    }
  }

  initials(name: string) {
    return name.split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');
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
    this.view.set('overview');
    this.query.set('');
    this.router.navigateByUrl('/signin');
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
