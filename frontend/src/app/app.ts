// The page: pending queue on the left, review form on the right.
import { Component, DestroyRef, inject, signal } from '@angular/core';
import { ApiService, HitlRequest } from './api.service';
import { Review } from './review';

@Component({
  selector: 'app-root',
  imports: [Review],
  template: `
    <header>
      <h1>LangGate</h1>
      <button (click)="newDemo()">+ New demo refund</button>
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
        <!-- tracking by id gives each request a fresh form -->
        @for (r of selected() ? [selected()!] : []; track r.id) {
          <app-review [request]="r" (done)="finished($event)" />
        } @empty {
          <p>Select a request to review.</p>
        }
      </section>
    </main>
  `,
})
export class App {
  private api = inject(ApiService);

  readonly pending = signal<HitlRequest[]>([]);
  readonly selected = signal<HitlRequest | null>(null);
  readonly message = signal('');

  constructor() {
    this.refresh();
    // Polling is enough for now; live updates (SSE) come in Phase 2.
    const timer = setInterval(() => this.refresh(), 3000);
    inject(DestroyRef).onDestroy(() => clearInterval(timer));
  }

  refresh() {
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
