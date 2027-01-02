// The page: side menu, the queue, and the request being reviewed.
import { Component, computed, DestroyRef, effect, ElementRef, inject, signal, untracked, viewChild } from '@angular/core';
import { Router, RouterOutlet } from '@angular/router';
import { EMPTY, expand, forkJoin, reduce } from 'rxjs';
import { Agents } from './agents';
import { Nav } from './nav';
import { Settings } from './settings';
import { ApiService, EmergencyStop, HitlRequest, QueueSummary } from './api.service';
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

type View = 'overview' | 'queue' | 'audit' | 'team' | 'policies' | 'settings' | 'security' | 'agents' | 'reports';
type Tab = 'open' | 'attention' | 'decided' | 'all';
const TABS: Tab[] = ['open', 'attention', 'decided', 'all'];
const STATE = { open: 'open', attention: 'investigate', decided: 'closed', all: '' } as const;
const PAGE = { open: 200, attention: 200, decided: 50, all: 50 };
const NONE: Record<Tab, boolean> = { open: false, attention: false, decided: false, all: false };

function tabOf(r: HitlRequest): Tab {
  if (r.status === 'PENDING' || r.status === 'RESUMING') return 'open';
  return r.status === 'UNKNOWN' ? 'attention' : 'decided';
}

@Component({
  selector: 'app-root',
  imports: [Review, RouterOutlet, GraphView, AuditLog, History, Users, Policies, Password, Settings, QueueFilters, Resolve, NewRequest, Agents, Reports, Overview, RequestRows, Icon, Logo],
  host: {
    '(document:keydown)': 'shortcut($event)',
    '(document:click)': 'outside($event)',
    '(window:resize)': 'menu.set(null)',
  },
  template: `
    @if (auth.user(); as user) {
    <div class="shell">
      <aside class="rail">
        <app-logo />
        @if (organization(); as org) {
          <div class="org"><b aria-hidden="true">{{ initials(org.name) }}</b><span>{{ org.name }}</span></div>
        }
        <nav aria-label="Main">
          @for (item of menuItems(); track item.id) {
            <button [class.on]="view() === item.id" [class.apart]="item.apart" [attr.aria-current]="view() === item.id ? 'page' : null" (click)="show(item.id)">
              <app-icon [name]="item.icon" /><span>{{ item.name }}</span>
              @if (item.id === 'queue' && summary()?.pending) {
                <em class="count">{{ summary()?.pending }}</em>
              }
            </button>
          }
        </nav>
        <div class="who" #who>
          <button #account class="account" aria-haspopup="true" [attr.aria-expanded]="!!menu()" (click)="toggleMenu(account)">
            <b class="avatar" aria-hidden="true">{{ initials(organization()?.full_name || user.username) }}</b>
            <span><strong>{{ organization()?.full_name || user.username }}</strong><small>{{ roleName(user.role) }}</small></span>
            <app-icon name="chevron" />
          </button>
          @if (menu(); as at) {
            <div class="pop" [style.top.px]="at.top" [style.bottom.px]="at.bottom" [style.left.px]="at.left">
              <button (click)="menu.set(null); show('security')">Account security</button>
              <hr />
              <button (click)="menu.set(null); signOut()">Sign out</button>
            </div>
          }
        </div>
      </aside>

      <div class="work" [class.fit]="view() === 'queue' && !user.mfa_needed">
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
        @if (stoppedAgents().length && view() !== 'agents') {
          <p class="halt" role="alert"><b>Stopped agents:</b> {{ stoppedAgents().join(', ') }}. <button class="link" (click)="nav.go('agents', 'emergency')">Manage</button></p>
        }
        @if (message()) {
          <p [class]="failed() ? 'alert' : 'message'" role="status">{{ message() }}</p>
        }

        <div class="page">
        @if (user.mfa_needed) {
          <app-password />
        } @else if (view() === 'reports') {
          <app-reports />
        } @else if (view() === 'audit') {
          <app-audit-log />
        } @else if (view() === 'settings' || view() === 'security') {
          <app-settings (renamed)="reloadOrganization()" />
        } @else if (view() === 'team') {
          <app-users />
        } @else if (view() === 'policies') {
          <app-policies />
        } @else if (view() === 'agents') {
          <app-agents (stopChanged)="refresh()" />
        } @else if (view() === 'overview') {
          <app-overview [pending]="pending()" [recent]="decided()" [total]="summary()?.pending ?? 0" [now]="now()" [left]="left" [claimer]="claimedBy" [stop]="stop()" (openRequest)="openRequest($event)" (drill)="drill($event.tab, $event.filters)" />
        } @else {
          <div class="queue" [class.has]="openId() || creating()" [class.expanded]="expanded()">
            <header class="bar qhead">
              <div>
                <h1>Approval queue</h1>
                <p>
                  <b class="num">{{ summary()?.pending ?? 0 }}</b> pending,
                  <b class="num stop">{{ summary()?.high_risk_pending ?? 0 }}</b> of them high risk,
                  <b class="num amber">{{ summary()?.needs_checking ?? 0 }}</b> to check
                </p>
              </div>
              @if (auth.canStart() && organization()?.built_in_workflows) {
                <button class="primary" (click)="creating.set(!creating())">
                  {{ creating() ? 'Close' : 'New request' }}
                </button>
              }
            </header>
            <div class="split">
              <aside class="qlist" aria-label="Requests">
                <app-queue-filters [current]="filters()" (changed)="applyFilters($event)" />
                <div class="tabs">
                  <button [class.on]="tab() === 'open'" [attr.aria-pressed]="tab() === 'open'" (click)="tab.set('open')">Pending <em>{{ total('open') }}</em></button>
                  <button [class.on]="tab() === 'attention'" [attr.aria-pressed]="tab() === 'attention'" (click)="tab.set('attention')">Needs checking <em>{{ total('attention') }}</em></button>
                  <button [class.on]="tab() === 'decided'" [attr.aria-pressed]="tab() === 'decided'" (click)="tab.set('decided')">Recently decided <em>{{ total('decided') }}</em></button>
                  <button [class.on]="tab() === 'all'" [attr.aria-pressed]="tab() === 'all'" (click)="tab.set('all')">All <em>{{ total('all') }}</em></button>
                  @if (filtered()) {
                    <button class="link" (click)="clearFilters()">Clear filters</button>
                  }
                </div>
                <div class="scroller" #rowsBox (scroll)="remember(rowsBox.scrollTop)">
                  @if (tab() === 'open') {
                    @if (retrying().length) {
                      <h2>Waiting to retry</h2>
                      <app-rows [compact]="true" [rows]="retrying()" [selected]="openId()" note="Will be tried again" (open)="openRequest($event)" />
                    }
                    @if (carrying().length) {
                      <h2>Being carried out</h2>
                      <app-rows [compact]="true" [rows]="carrying()" [selected]="openId()" note="Approved, not finished yet" (open)="openRequest($event)" />
                    }
                    <app-rows [compact]="true" [rows]="pending()" [selected]="openId()" [now]="now()" [claimer]="claimedBy" [empty]="filtered() ? 'No waiting request matches.' : 'Nothing is waiting.'" (open)="openRequest($event)" />
                  } @else if (tab() === 'attention') {
                    <app-rows [compact]="true" [rows]="unknown()" [selected]="openId()" note="Outcome not confirmed" [empty]="filtered() ? 'Nothing to check matches.' : 'Nothing needs checking.'" (open)="openRequest($event)" />
                  } @else if (tab() === 'decided') {
                    <app-rows [compact]="true" [rows]="decided()" [done]="true" [selected]="openId()" [empty]="filtered() ? 'No decided request matches.' : 'No decisions yet.'" (open)="openRequest($event)" />
                  } @else {
                    <app-rows [compact]="true" [rows]="everything()" [done]="true" [selected]="openId()" [empty]="filtered() ? 'No request matches.' : 'No requests yet.'" (open)="openRequest($event)" />
                  }
                  @if (hasMore(tab())) {
                    <button (click)="showMore(tab())">Show more</button>
                  }
                </div>
              </aside>

              <section class="qdetail" #pane aria-label="Selected request">
                @if (creating() && auth.canStart()) {
                  <app-new-request (created)="created()" />
                } @else if (openId()) {
                  <div class="pane-bar">
                    <button class="link back" (click)="nav.go('queue')">‹ Back to queue</button>
                    <span class="id">Request #{{ openId().slice(0, 8) }}</span>
                    <span class="steps">
                      <button [disabled]="position() <= 0" (click)="step(-1)">‹ Previous</button>
                      <span aria-live="polite">{{ position() < 0 ? '–' : position() + 1 }} of {{ rows().length }}{{ hasMore(tab()) ? '+' : '' }}</span>
                      <button [disabled]="position() < 0 || position() + 1 >= rows().length" (click)="step(1)">Next ›</button>
                      <button class="expand" [attr.aria-pressed]="expanded()" (click)="expanded.set(!expanded())">{{ expanded() ? 'Restore' : 'Expand' }}</button>
                    </span>
                  </div>
                  @if (selected(); as open) {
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
                              <span class="left">{{ timeLeft(r) }}</span>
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
                    <p class="empty">{{ missing() ? 'This request was not found.' : 'Loading…' }}</p>
                  }
                } @else {
                  <p class="empty">Choose a request to see it here. Nothing runs until a person lets it through.</p>
                }
              </section>
            </div>
          </div>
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
  readonly nav = inject(Nav);
  readonly auth = inject(AuthService);

  // One list for each queue, filtered and counted by the server.
  private readonly lists = signal<Record<Tab, HitlRequest[]>>({ open: [], attention: [], decided: [], all: [] });
  private readonly totals = signal<Record<Tab, number>>({ open: 0, attention: 0, decided: 0, all: 0 });
  private readonly more = signal<Record<Tab, boolean>>(NONE);
  private pagesWanted: Record<Tab, number> = { open: 1, attention: 1, decided: 1, all: 1 };
  readonly summary = signal<QueueSummary | null>(null);
  private readonly known = computed(() => {
    const { open, attention, decided, all } = this.lists();
    return [...new Map([...all, ...decided, ...attention, ...open].map((r) => [r.id, r])).values()];
  });
  readonly retrying = computed(() =>
    this.lists().open.filter((r) => r.status === 'RESUMING' && r.execution_status === 'RETRY_SCHEDULED'),
  );
  readonly carrying = computed(() =>
    this.lists().open.filter((r) => r.status === 'RESUMING' && r.execution_status !== 'RETRY_SCHEDULED'),
  );
  readonly pending = computed(() => this.lists().open.filter((r) => r.status === 'PENDING'));
  readonly unknown = computed(() => this.lists().attention);
  readonly decided = computed(() => this.lists().decided);
  readonly everything = computed(() => this.lists().all);
  readonly stop = signal<EmergencyStop | null>(null);
  readonly actionState = executionLabel;
  readonly creating = signal(false);
  readonly organization = signal<{ name: string; workspace: string | null; full_name: string | null; built_in_workflows: boolean } | null>(null);
  readonly filters = signal<Record<string, string>>({});
  readonly filtered = computed(() =>
    Object.entries(this.filters()).some(([key, value]) => key !== 'sort' && value),
  );
  private latest = 0; // so a slow, older answer never replaces a newer one
  readonly selected = signal<HitlRequest | null>(null);
  readonly message = signal('');
  readonly failed = signal(false); // true shows the message in red
  // The screen in the address bar, limited to what this role may open.
  readonly view = computed<View>(() => {
    const asked = this.nav.path()[0] as View;
    if (asked === 'security' || this.menuItems().some((i) => i.id === asked)) return asked;
    return this.seesNumbers() ? 'overview' : 'queue';
  });
  readonly openId = computed(() => (this.view() === 'queue' ? (this.nav.path()[1] ?? '') : ''));
  readonly tab = signal<Tab>('open');
  readonly expanded = signal(false);
  readonly missing = signal(false);
  readonly menu = signal<{ top: number | null; bottom: number | null; left: number } | null>(null);
  readonly stoppedAgents = signal<string[]>([]);
  readonly total = (tab: Tab) => this.totals()[tab];
  readonly hasMore = (tab: Tab) => this.more()[tab];
  readonly rows = computed(() =>
    this.tab() === 'open' ? [...this.retrying(), ...this.carrying(), ...this.pending()] : this.lists()[this.tab()],
  );
  readonly position = computed(() => this.rows().findIndex((r) => r.id === this.openId()));
  private readonly who = viewChild<ElementRef<HTMLElement>>('who');
  private readonly rowsBox = viewChild<ElementRef<HTMLElement>>('rowsBox');
  private readonly pane = viewChild<ElementRef<HTMLElement>>('pane');
  private scrolled: Record<Tab, number> = { open: 0, attention: 0, decided: 0, all: 0 }; // each tab keeps its place
  private pageScroll = 0; // the list's place on a phone, where the page itself scrolls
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
      if (!this.username()) return;
      untracked(() => {
        const asked = this.nav.takeAsked();
        router.navigateByUrl('/', { replaceUrl: true }).then(() => asked && this.nav.restore(asked));
      });
    });
    // Each tab returns to where it was left, also after visiting another screen.
    effect(() => {
      const box = this.rowsBox();
      const tab = this.tab();
      if (box) setTimeout(() => (box.nativeElement.scrollTop = this.scrolled[tab]));
    });
    let previous = '';
    effect(() => {
      const id = this.openId();
      if (!this.username()) return;
      untracked(() => this.opened(id, previous));
      previous = id;
    });
    effect((onCleanup) => {
      // The top search asks the server, so older requests are found too.
      const q = this.query().trim();
      if (!q || !this.username()) return this.found.set([]);
      const wait = setTimeout(() => this.api.list('', 8, { q }).subscribe({
        next: (r) => this.found.set(r.body ?? []),
        error: () => this.found.set([]),
      }), 250);
      onCleanup(() => clearTimeout(wait));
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

  private readonly found = signal<HitlRequest[]>([]);
  readonly by = askedBy;
  readonly age = ago;
  readonly left = (r: HitlRequest) => this.timeLeft(r);
  readonly claimedBy = (r: HitlRequest) => this.claimer(r);
  readonly seesNumbers = computed(() => this.auth.canDecide() || this.auth.canAudit());

  // Only the pages this role may open. The server enforces the same rules.
  readonly menuItems = computed(() => {
    const admin = this.auth.user()?.role === 'ADMIN';
    const items: { id: View; name: string; icon: string; show: boolean; apart?: boolean }[] = [
      { id: 'overview', name: 'Overview', icon: 'home', show: this.seesNumbers() },
      { id: 'queue', name: 'Approvals', icon: 'check', show: true },
      { id: 'agents', name: 'Agents', icon: 'layers', show: admin },
      { id: 'policies', name: 'Policies', icon: 'shield', show: admin },
      { id: 'audit', name: 'Audit log', icon: 'log', show: this.auth.canAudit() },
      { id: 'team', name: 'Team', icon: 'team', show: admin, apart: true },
      { id: 'reports', name: 'Reports', icon: 'chart', show: this.seesNumbers(), apart: !admin },
      { id: 'settings', name: 'Settings', icon: 'gear', show: true },
    ];
    return items.filter((i) => i.show);
  });

  readonly hits = computed(() => {
    const q = this.query().trim().toLowerCase();
    const pages = this.menuItems().map((n) => ({ id: n.id as string, name: n.name, kind: 'Page', request: null as HitlRequest | null }));
    const requests = [...new Map([...this.found(), ...this.known()].map((r) => [r.id, r])).values()].map((r) => ({ id: r.id, name: r.summary, kind: 'Request', request: r as HitlRequest | null }));
    return [...pages, ...requests].filter((h) => h.name.toLowerCase().includes(q)).slice(0, 8);
  });

  readonly alerts = computed(() =>
    [...this.unknown(), ...this.pending().filter((r) => r.escalated_at || r.risk_level === 'CRITICAL')].slice(0, 8),
  );

  alertText(r: HitlRequest) {
    if (r.status === 'UNKNOWN') return r.execution_status === 'DEAD_LETTER' ? 'Gave up: nothing was sent' : 'Outcome not confirmed';
    return r.escalated_at ? 'Escalated: still waiting' : 'Critical risk';
  }

  show(view: View) {
    this.nav.go(view);
    this.message.set('');
  }

  openRequest(r: HitlRequest) {
    if (!this.openId()) this.pageScroll = scrollY;
    if (this.tab() !== 'all') this.tab.set(tabOf(r));
    this.creating.set(false);
    this.message.set('');
    this.nav.go('queue', r.id);
  }

  // Runs when the address points at another request, or at none.
  private opened(id: string, previous: string) {
    this.missing.set(false);
    if (!id) {
      this.selected.set(null);
      if (previous) setTimeout(() => scrollTo(0, this.pageScroll));
      return;
    }
    scrollTo(0, 0);
    const pane = this.pane();
    if (pane) pane.nativeElement.scrollTop = 0;
    const known = this.known().find((r) => r.id === id);
    this.selected.set(known ?? null);
    if (!known) this.fetch(id);
  }

  // A direct link to a request that is not in the lists.
  private fetch(id: string) {
    this.api.request(id).subscribe({
      next: (r) => {
        if (this.openId() !== id) return;
        this.selected.set(r);
        if (this.tab() !== 'all') this.tab.set(tabOf(r));
      },
      error: () => this.missing.set(true),
    });
  }

  step(by: number) {
    const next = this.rows()[this.position() + by];
    if (next) this.nav.replace('queue', next.id);
  }

  remember(top: number) {
    this.scrolled[this.tab()] = top;
  }

  toggleMenu(button: HTMLElement) {
    if (this.menu()) return this.menu.set(null);
    const at = button.getBoundingClientRect();
    const above = at.top > 130;
    this.menu.set({
      top: above ? null : at.bottom + 6,
      bottom: above ? innerHeight - at.top + 6 : null,
      left: Math.max(8, Math.min(at.left, innerWidth - 228)),
    });
  }

  outside(event: Event) {
    if (this.menu() && !this.who()?.nativeElement.contains(event.target as Node)) this.menu.set(null);
  }

  drill(tab: Tab, filters: Record<string, string>) {
    this.applyFilters(filters);
    this.tab.set(tab);
    this.show('queue');
  }

  clearFilters() {
    this.applyFilters({});
  }

  reloadOrganization() {
    this.api.organization().subscribe({ next: (o) => this.organization.set(o), error: () => {} });
  }

  pick(hit: { id: string; request: HitlRequest | null }) {
    this.query.set('');
    if (hit.request) this.openRequest(hit.request);
    else this.show(hit.id as View);
  }

  shortcut(event: KeyboardEvent) {
    if (event.key === 'Escape' && this.menu()) {
      this.menu.set(null);
      this.who()?.nativeElement.querySelector('button')?.focus();
    }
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
    const live = this.known().find((r) => r.id === request.id);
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
    const live = this.known().find((r) => r.id === open.id);
    return live && live.status === open.status ? live : open;
  }

  statusOf(request: HitlRequest) {
    return this.known().find((r) => r.id === request.id)?.status ?? request.status;
  }

  signOut() {
    this.auth.logout();
    this.nav.clear();
    this.tab.set('open');
    this.filters.set({});
    this.query.set('');
    this.router.navigateByUrl('/signin');
    this.creating.set(false);
    this.selected.set(null);
    this.lists.set({ open: [], attention: [], decided: [], all: [] });
    this.totals.set({ open: 0, attention: 0, decided: 0, all: 0 });
    this.more.set(NONE);
    this.summary.set(null);
    this.found.set([]);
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
      if (this.auth.user()?.role === 'ADMIN') {
        this.api.agents().subscribe({ next: (a) => this.stoppedAgents.set(a.filter((x) => x.stopped).map((x) => x.name)), error: () => {} });
      }
    }
    this.api.queueSummary().subscribe({ next: (c) => this.summary.set(c), error: () => {} });
    forkJoin(TABS.map((tab) => this.pages(tab))).subscribe({
      next: (answers) => {
        if (mine !== this.latest) return;
        const of = <T>(pick: (a: (typeof answers)[number]) => T) =>
          Object.fromEntries(TABS.map((tab, i) => [tab, pick(answers[i])])) as Record<Tab, T>;
        this.lists.set(of((a) => a.items));
        this.totals.set(of((a) => a.total));
        this.more.set(of((a) => a.more));
      },
      error: () => this.fail('Cannot reach the server. Check your connection and try again.'),
    });
  }

  // Follows the server's cursor for as many pages as have been asked for.
  private pages(tab: Tab) {
    const filters = { ...this.filters() };
    // A time limit only means something while a request is waiting, and history stays newest first.
    if (tab === 'attention' || tab === 'decided') filters['sla_status'] = '';
    if (tab === 'decided' || tab === 'all') filters['sort'] = 'newest';
    return this.api.list(STATE[tab], PAGE[tab], filters).pipe(
      expand((response, index) => {
        const next = response.headers.get('X-Next-Cursor');
        return next && index + 1 < this.pagesWanted[tab]
          ? this.api.list(STATE[tab], PAGE[tab], filters, next)
          : EMPTY;
      }),
      reduce(
        (so_far, response) => ({
          items: [...so_far.items, ...(response.body ?? [])],
          more: response.headers.has('X-Next-Cursor'),
          total: Number(response.headers.get('X-Total-Count') ?? 0),
        }),
        { items: [] as HitlRequest[], more: false, total: 0 },
      ),
    );
  }

  showMore(tab: Tab) {
    this.pagesWanted[tab]++;
    this.refresh();
  }

  applyFilters(filters: Record<string, string>) {
    this.pagesWanted = { open: 1, attention: 1, decided: 1, all: 1 };
    this.filters.set(filters);
    this.refresh();
  }

  created() {
    this.creating.set(false);
    this.tab.set('open');
    this.notify('Request created. It is waiting for approval.');
    this.refresh();
  }

  roleName(role: string) {
    const name = role.replace(/_/g, ' ').toLowerCase();
    return name.charAt(0).toUpperCase() + name.slice(1);
  }

  reopened(text: string) {
    this.notify(text);
    this.nav.replace('queue');
    this.refresh();
  }

  finished(result: string) {
    this.notify(`Done: ${result}`);
    this.nav.replace('queue');
    this.refresh();
  }
}
