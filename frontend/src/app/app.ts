// The page: pending queue on the left, review form on the right.
import { Component, computed, DestroyRef, effect, inject, signal, untracked } from '@angular/core';
import { EMPTY, expand, forkJoin, reduce } from 'rxjs';
import { ApiService, HitlRequest } from './api.service';
import { AuditLog } from './audit-log';
import { AuthService } from './auth.service';
import { EventsService } from './events.service';
import { GraphView } from './graph-view';
import { History } from './history';
import { Login } from './login';
import { Password } from './password';
import { QueueFilters } from './queue-filters';
import { Policies } from './policies';
import { Resolve } from './resolve';
import { Review } from './review';
import { Users } from './users';

@Component({
  selector: 'app-root',
  imports: [Review, Login, GraphView, AuditLog, History, Users, Policies, Password, QueueFilters, Resolve],
  template: `
    @if (auth.user(); as user) {
    <header>
      <h1>LangGate</h1>
      <div>
        <span>{{ user.username }} ({{ user.role }})</span>
        @if (auth.canStart() && demo()) {
          <button (click)="newDemo(400)">+ New demo refund</button>
          <button (click)="newDemo(900)">+ High-risk refund</button>
          <button (click)="newReplacement()">+ Replacement part</button>
          <button (click)="newVisit()">+ Service visit</button>
        }
        @if (auth.canAudit()) {
          <button (click)="toggle('audit')">
            {{ view() === 'audit' ? 'Back to queue' : 'Audit log' }}
          </button>
        }
        @if (user.role === 'ADMIN') {
          <button (click)="toggle('users')">
            {{ view() === 'users' ? 'Back to queue' : 'Users' }}
          </button>
          <button (click)="toggle('policies')">
            {{ view() === 'policies' ? 'Back to queue' : 'Policies' }}
          </button>
        }
        <button (click)="toggle('password')">
          {{ view() === 'password' ? 'Back to queue' : 'Change password' }}
        </button>
        <button (click)="signOut()">Sign out</button>
      </div>
    </header>

    @if (message()) {
      <p [class]="failed() ? 'alert' : 'message'">{{ message() }}</p>
    }

    @if (view() === 'audit' && auth.canAudit()) {
      <app-audit-log />
    } @else if (view() === 'password') {
      <app-password />
    } @else if (view() === 'users' && user.role === 'ADMIN') {
      <app-users />
    } @else if (view() === 'policies' && user.role === 'ADMIN') {
      <app-policies />
    } @else {
    <main>
      <section>
        @if (auth.canStart()) {
          <h2>New complaint</h2>
          <textarea
            #complaint
            rows="3"
            placeholder="Order CSO-12345: my laptop battery failed, please refund Rs 800."
          ></textarea>
          <button [disabled]="reading()" (click)="readComplaint(complaint)">
            {{ reading() ? 'Reading...' : 'Ask AI to propose an action' }}
          </button>
        }
        <h2>Pending ({{ pending().length }}{{ morePending() ? '+' : '' }})</h2>
        <app-queue-filters (changed)="applyFilters($event)" />
        @for (r of pending(); track r.id) {
          <button class="item" [class.active]="selected()?.id === r.id" (click)="selected.set(r)">
            <b [class]="r.risk_level">{{ r.risk_level }}</b> {{ r.summary }}
            <small class="timer">
              {{ timeLeft(r) }}
              @if (claimer(r); as who) {
                · claimed by {{ who }}
              }
            </small>
          </button>
        } @empty {
          <p>{{ filtered() ? 'No pending request matches.' : 'Nothing waiting. Create a demo refund.' }}</p>
        }

        @if (morePending()) {
          <button (click)="showMorePending()">Show more pending</button>
        }

        @if (unknown().length) {
          <h2>Needs checking ({{ unknown().length }})</h2>
          @for (r of unknown(); track r.id) {
            <button class="item" [class.active]="selected()?.id === r.id" (click)="selected.set(r)">
              <b>UNKNOWN</b> {{ r.summary }}
            </button>
          }
        }

        <h2>Recently decided</h2>
        @for (r of decided(); track r.id) {
          <button class="item" [class.active]="selected()?.id === r.id" (click)="selected.set(r)">
            <b>{{ r.status }}</b> {{ r.summary }}
          </button>
        } @empty {
          <p>No decisions yet.</p>
        }
        @if (moreDecided()) {
          <button (click)="showMore()">Show more</button>
        }
      </section>

      <section>
        @if (stale()) {
          <p class="error">This request is no longer pending.</p>
        }
        <!-- tracking by id gives each request a fresh form -->
        @for (r of selected() ? [selected()!] : []; track r.id) {
          @if (statusOf(r) === 'PENDING' && auth.canDecide()) {
            <p>
              @if (claimer(r); as who) {
                Claimed by <b>{{ who }}</b>
                @if (who === auth.user()?.username || auth.user()?.role === 'ADMIN') {
                  <button (click)="release(r)">Release</button>
                }
              } @else {
                <button (click)="claim(r)">Claim</button>
              }
            </p>
          }
          <app-graph [requestId]="r.id" [status]="statusOf(r)" />
          @if (statusOf(r) === 'UNKNOWN' && auth.user()?.role === 'ADMIN') {
            <app-resolve [request]="r" (done)="finished($event)" />
          }
          <app-review [request]="r" (done)="finished($event)" />
          @if (r.status !== 'PENDING' && (auth.canDecide() || auth.canAudit())) {
            <app-history [request]="r" (reopened)="reopened($event)" />
          }
        } @empty {
          <p>Select a request to review.</p>
        }
      </section>
    </main>
    }
    } @else {
      <app-login />
    }
  `,
})
export class App {
  private api = inject(ApiService);
  readonly auth = inject(AuthService);

  private readonly all = signal<HitlRequest[]>([]);
  readonly pending = computed(() => this.all().filter((r) => r.status === 'PENDING'));
  readonly decided = computed(() =>
    this.all().filter((r) => !['PENDING', 'RESUMING', 'UNKNOWN'].includes(r.status)),
  );
  readonly unknown = signal<HitlRequest[]>([]);
  readonly demo = signal(false);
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
  readonly reading = signal(false);
  readonly view = signal<'queue' | 'audit' | 'users' | 'policies' | 'password'>('queue');
  private readonly now = signal(Date.now());

  private events = inject(EventsService);
  private username = computed(() => this.auth.user()?.username);

  // True when the open request was decided elsewhere.
  readonly stale = computed(() => {
    const open = this.selected();
    return open?.status === 'PENDING' && this.statusOf(open) !== 'PENDING';
  });

  constructor() {
    this.auth.restore(); // stay signed in after a page reload
    this.api.config().subscribe((c) => this.demo.set(c.demo));
    const clock = setInterval(() => this.now.set(Date.now()), 1000);
    inject(DestroyRef).onDestroy(() => clearInterval(clock));
    effect((onCleanup) => {
      if (this.username()) {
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

  toggle(view: 'audit' | 'users' | 'policies' | 'password') {
    this.view.set(this.view() === view ? 'queue' : view);
  }

  statusOf(request: HitlRequest) {
    return this.all().find((r) => r.id === request.id)?.status ?? request.status;
  }

  signOut() {
    this.auth.logout();
    this.view.set('queue');
    this.selected.set(null);
    this.all.set([]);
    this.unknown.set([]);
    this.notify('');
  }

  refresh() {
    if (!this.auth.user()) return;
    // Fetched separately, so decided requests never push pending ones off the list.
    const mine = ++this.latest;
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
      error: () => this.fail('Cannot reach the server. Is uvicorn running?'),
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

  newDemo(amount: number) {
    const order = `CSO-${Math.floor(10000 + Math.random() * 90000)}`;
    this.api.startDemo(order, amount).subscribe(() => {
      this.notify('');
      this.refresh();
    });
  }

  readComplaint(box: HTMLTextAreaElement) {
    const text = box.value.trim();
    if (text.length < 10) {
      this.fail('Write the complaint first (at least 10 characters).');
      return;
    }
    this.reading.set(true);
    this.api.startFromComplaint(text).subscribe({
      next: () => {
        box.value = '';
        this.reading.set(false);
        this.notify('');
        this.refresh();
      },
      error: (e) => {
        this.reading.set(false);
        this.fail(e.error?.detail ?? 'Could not reach the server.');
      },
    });
  }

  newReplacement() {
    const order = `CSO-${Math.floor(10000 + Math.random() * 90000)}`;
    this.api.startReplacement(order, 'battery').subscribe(() => {
      this.notify('');
      this.refresh();
    });
  }

  newVisit() {
    const order = `CSO-${Math.floor(10000 + Math.random() * 90000)}`;
    const soon = new Date(Date.now() + 3 * 86_400_000).toISOString().slice(0, 10);
    this.api.startVisit(order, soon).subscribe(() => {
      this.notify('');
      this.refresh();
    });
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
