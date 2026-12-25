// The page: pending queue on the left, review form on the right.
import { Component, computed, DestroyRef, effect, inject, signal, untracked } from '@angular/core';
import { forkJoin } from 'rxjs';
import { ApiService, HitlRequest } from './api.service';
import { AuditLog } from './audit-log';
import { AuthService } from './auth.service';
import { EventsService } from './events.service';
import { GraphView } from './graph-view';
import { History } from './history';
import { Login } from './login';
import { Password } from './password';
import { Policies } from './policies';
import { Review } from './review';
import { Users } from './users';

@Component({
  selector: 'app-root',
  imports: [Review, Login, GraphView, AuditLog, History, Users, Policies, Password],
  template: `
    @if (auth.user(); as user) {
    <header>
      <h1>LangGate</h1>
      <div>
        <span>{{ user.username }} ({{ user.role }})</span>
        @if (auth.canStart()) {
          <button (click)="newDemo(400)">+ New demo refund</button>
          <button (click)="newDemo(900)">+ High-risk refund</button>
          <button (click)="newReplacement()">+ Replacement part</button>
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
        <label>
          <span>Search</span>
          <input
            #search
            type="search"
            placeholder="Order number or words"
            [value]="searchText()"
            (input)="searchFor(search.value)"
          />
        </label>
        <label>
          <span>Order</span>
          <select #order (change)="sortBy(order.value)">
            <option value="newest" [selected]="sort() === 'newest'">Newest first</option>
            <option value="oldest" [selected]="sort() === 'oldest'">Oldest first</option>
          </select>
        </label>
        <label>
          <span>Risk</span>
          <select #risk (change)="filterRisk(risk.value)">
            <option value="">All</option>
            @for (level of risks; track level) {
              <option [value]="level" [selected]="level === riskFilter()">{{ level }}</option>
            }
          </select>
        </label>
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
          <p>{{ searchText() ? 'No pending request matches.' : 'Nothing waiting. Create a demo refund.' }}</p>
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
    this.all().filter((r) => r.status !== 'PENDING' && r.status !== 'RESUMING'),
  );
  readonly risks = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
  readonly riskFilter = signal('');
  readonly searchText = signal('');
  readonly sort = signal('newest');
  private searchTimer?: ReturnType<typeof setTimeout>;
  readonly morePending = signal(false);
  readonly moreDecided = signal(false);
  private decidedLimit = 8;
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
    this.notify('');
  }

  refresh() {
    if (!this.auth.user()) return;
    // Fetched separately, so decided requests never push pending ones off the list.
    forkJoin({
      open: this.api.list('open', 200, this.riskFilter(), this.searchText(), this.sort()),
      done: this.api.list('decided', this.decidedLimit, this.riskFilter(), this.searchText(), 'newest'),
    }).subscribe({
      next: ({ open, done }) => {
        this.all.set([...(open.body ?? []), ...(done.body ?? [])]);
        this.morePending.set(open.headers.has('X-Next-Cursor'));
        this.moreDecided.set(done.headers.has('X-Next-Cursor') && this.decidedLimit < 200);
      },
      error: () => this.fail('Cannot reach the server. Is uvicorn running?'),
    });
  }

  filterRisk(risk: string) {
    this.riskFilter.set(risk);
    this.selected.set(null);
    this.refresh();
  }

  // Waits for a pause in typing, so each letter does not send a request.
  searchFor(text: string) {
    clearTimeout(this.searchTimer);
    this.searchTimer = setTimeout(() => {
      this.searchText.set(text.trim());
      this.selected.set(null);
      this.refresh();
    }, 300);
  }

  sortBy(sort: string) {
    this.sort.set(sort);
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
