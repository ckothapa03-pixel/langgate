// The page: pending queue on the left, review form on the right.
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { ApiService, HitlRequest } from './api.service';
import { AuthService } from './auth.service';
import { EventsService } from './events.service';
import { Login } from './login';
import { Review } from './review';

@Component({
  selector: 'app-root',
  imports: [Review, Login],
  template: `
    @if (auth.user(); as user) {
    <header>
      <h1>LangGate</h1>
      <div>
        <span>{{ user.username }} ({{ user.role }})</span>
        @if (auth.canStart()) {
          <button (click)="newDemo()">+ New demo refund</button>
        }
        <button (click)="signOut()">Sign out</button>
      </div>
    </header>

    @if (message()) {
      <p class="message">{{ message() }}</p>
    }

    <main>
      <section>
        <h2>Pending ({{ pending().length }})</h2>
        @for (r of pending(); track r.id) {
          <button class="item" [class.active]="selected()?.id === r.id" (click)="selected.set(r)">
            <b [class]="r.risk_level">{{ r.risk_level }}</b> {{ r.summary }}
          </button>
        } @empty {
          <p>Nothing waiting. Create a demo refund.</p>
        }
      </section>

      <section>
        @if (stale()) {
          <p class="error">This request is no longer pending.</p>
        }
        <!-- tracking by id gives each request a fresh form -->
        @for (r of selected() ? [selected()!] : []; track r.id) {
          <app-review [request]="r" (done)="finished($event)" />
        } @empty {
          <p>Select a request to review.</p>
        }
      </section>
    </main>
    } @else {
      <app-login />
    }
  `,
})
export class App {
  private api = inject(ApiService);
  readonly auth = inject(AuthService);

  readonly pending = signal<HitlRequest[]>([]);
  readonly selected = signal<HitlRequest | null>(null);
  readonly message = signal('');

  private events = inject(EventsService);
  private username = computed(() => this.auth.user()?.username);

  // True when the open request was decided elsewhere.
  readonly stale = computed(() => {
    const open = this.selected();
    return !!open && !this.pending().some((r) => r.id === open.id);
  });

  constructor() {
    this.auth.restore(); // stay signed in after a page reload
    effect((onCleanup) => {
      if (this.username()) {
        onCleanup(untracked(() => this.events.listen(() => this.refresh())));
      }
    });
  }

  signOut() {
    this.auth.logout();
    this.selected.set(null);
    this.pending.set([]);
    this.message.set('');
  }

  refresh() {
    if (!this.auth.user()) return;
    this.api.list().subscribe({
      next: (all) => this.pending.set(all.filter((r) => r.status === 'PENDING')),
      error: () => this.message.set('Cannot reach the server. Is uvicorn running?'),
    });
  }

  newDemo() {
    const order = `CSO-${Math.floor(10000 + Math.random() * 90000)}`;
    this.api.startDemo(order, 400).subscribe(() => {
      this.message.set('');
      this.refresh();
    });
  }

  finished(result: string) {
    this.message.set(`Done: ${result}`);
    this.selected.set(null);
    this.refresh();
  }
}
