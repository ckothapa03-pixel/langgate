// The first screen: how many actions are at each gate.
import { Component, computed, inject, input, OnInit, signal } from '@angular/core';
import { ApiService, Report } from './api.service';
import { Gates, GateStat } from './ui/gates';

@Component({
  selector: 'app-overview',
  imports: [Gates],
  template: `
    <header class="bar">
      <h1>Overview</h1>
      <select aria-label="Period" #period (change)="load(+period.value)">
        <option value="1">Last 24 hours</option>
        <option value="7">Last 7 days</option>
        <option value="30">Last 30 days</option>
      </select>
    </header>
    @if (error()) {
      <p class="error">{{ error() }}</p>
    }
    <app-gates class="board" [stats]="stats()" />
  `,
})
export class Overview implements OnInit {
  private api = inject(ApiService);
  readonly waiting = input.required<number>();
  private days = 1;
  private readonly report = signal<Report | null>(null);
  readonly error = signal('');
  readonly stats = computed<GateStat[]>(() => {
    const r = this.report();
    return [
      { value: r ? String(r.created) : '–', label: 'Proposed' },
      { value: String(this.waiting()), label: 'Awaiting review', hot: true },
      { value: r ? String(r.executed) : '–', label: 'Executed' },
    ];
  });

  ngOnInit() {
    this.load(this.days);
  }

  load(days: number) {
    this.days = days;
    this.error.set('');
    this.api.report(days).subscribe({
      next: (r) => this.report.set(r),
      error: () => this.error.set('Could not load the numbers.'),
    });
  }
}
