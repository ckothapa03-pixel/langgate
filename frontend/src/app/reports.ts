// How the queue is doing: what is waiting, how fast decisions are made, and by whom.
import { Component, computed, inject, OnInit, signal } from '@angular/core';
import { ApiService, Report } from './api.service';

@Component({
  selector: 'app-reports',
  template: `
    <section class="panel">
      <h2>Reports</h2>
      <div class="tabs">
        @for (option of periods; track option) {
          <button [class.on]="days() === option" (click)="load(option)">Last {{ option }} days</button>
        }
      </div>
      @if (error()) {
        <p class="error">{{ error() }}</p>
      }
      @if (report(); as r) {
        <dl class="figures">
          <div><dt>Waiting now</dt><dd>{{ r.waiting_now }}</dd></div>
          <div><dt>Escalated</dt><dd>{{ r.escalated_now }}</dd></div>
          <div><dt>About to expire</dt><dd>{{ r.due_soon_now }}</dd></div>
          <div><dt>Requests created</dt><dd>{{ r.created }}</dd></div>
          <div><dt>Typical time to decide</dt><dd>{{ duration(r.median_decision_minutes) }}</dd></div>
          <div><dt>Rejected</dt><dd>{{ r.rejected_percent === null ? 'none yet' : r.rejected_percent + '%' }}</dd></div>
          <div><dt>Refunds approved (INR)</dt><dd>{{ r.approved_refunds }}</dd></div>
          <div><dt>Expired undecided</dt><dd>{{ r.by_status['EXPIRED'] ?? 0 }}</dd></div>
        </dl>

        <h3>What happened to approved actions</h3>
        <p>Requests created in this period.</p>
        <dl class="figures outcomes">
          <div><dt>Confirmed by your service</dt><dd>{{ r.outcomes.confirmed_by_service }}</dd></div>
          <div><dt>Reported by an agent</dt><dd>{{ r.outcomes.reported_by_agent }}</dd></div>
          <div><dt>Marked done by an admin</dt><dd>{{ r.outcomes.confirmed_by_admin }}</dd></div>
          @if (r.outcomes.source_not_recorded) {
            <div><dt>Done, source not recorded</dt><dd>{{ r.outcomes.source_not_recorded }}</dd></div>
          }
          <div><dt>Simulated, nothing sent</dt><dd>{{ r.outcomes.simulated }}</dd></div>
          <div><dt>Waiting for an agent</dt><dd>{{ r.outcomes.waiting_for_agent }}</dd></div>
          <div><dt>Failed</dt><dd>{{ r.outcomes.failed }}</dd></div>
        </dl>
        <h3>Needs a person now</h3>
        <p>All time, not only this period. Open the queue to settle them.</p>
        <dl class="figures">
          <div><dt>Outcome unknown</dt><dd>{{ r.unknown_now }}</dd></div>
          <div><dt>Gave up retrying</dt><dd>{{ r.exhausted_now }}</dd></div>
        </dl>

        <h3>Requests per day</h3>
        @for (d of r.per_day; track d.day) {
          <div class="bar-row">
            <span>{{ d.day }}</span>
            <i [style.width.%]="(100 * d.created) / busiest()"></i>
            <b>{{ d.created }}</b>
          </div>
        } @empty {
          <p class="empty">No requests in this period.</p>
        }

        <h3>Reviewers</h3>
        @if (r.reviewers.length) {
          <table>
            <tr><th>Username</th><th>Decisions</th><th>Typical time</th></tr>
            @for (who of r.reviewers; track who.username) {
              <tr>
                <td>{{ who.username }}</td>
                <td>{{ who.decisions }}</td>
                <td>{{ duration(who.median_minutes) }}</td>
              </tr>
            }
          </table>
        } @else {
          <p class="empty">No decisions in this period.</p>
        }
      }
    </section>
  `,
})
export class Reports implements OnInit {
  private api = inject(ApiService);
  readonly periods = [7, 30, 90];
  readonly days = signal(30);
  readonly report = signal<Report | null>(null);
  readonly error = signal('');
  readonly busiest = computed(() => Math.max(1, ...(this.report()?.per_day ?? []).map((d) => d.created)));

  ngOnInit() {
    this.load(30);
  }

  load(days: number) {
    this.days.set(days);
    this.error.set('');
    this.api.report(days).subscribe({
      next: (r) => this.report.set(r),
      error: () => this.error.set('Could not load the report.'),
    });
  }

  duration(minutes: number | null) {
    if (minutes === null) return 'none yet';
    if (minutes < 1) return 'under a minute';
    return minutes < 90 ? `${Math.round(minutes)} min` : `${(minutes / 60).toFixed(1)} h`;
  }
}
