// Checkpoint history. Admins can reopen a rejected or expired request.
import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, input, output, signal } from '@angular/core';
import { ApiService, Checkpoint, HitlRequest } from './api.service';
import { AuthService } from './auth.service';

@Component({
  selector: 'app-history',
  imports: [DatePipe],
  template: `
    <h3>Checkpoint history</h3>
    <button (click)="load()">Show checkpoints</button>
    @if (error()) {
      <p class="error">{{ error() }}</p>
    }
    @if (checkpoints().length) {
      <!-- hidden rather than @if, so the table below can read these inputs -->
      <label [hidden]="!canReopen()">
        <span>Reason to reopen</span><input #reason type="text" />
      </label>
      <label [hidden]="!canReopen() || request().proposed_args['refund_amount'] === undefined">
        <span>New amount (optional)</span><input #amount type="number" />
      </label>
      <table>
        <tr>
          <th>Time</th>
          <th>Next step</th>
          <th>Amount</th>
          <th></th>
        </tr>
        @for (c of checkpoints(); track c.checkpoint_id) {
          <tr>
            <td>{{ c.created_at | date: 'HH:mm:ss' }}</td>
            <td>{{ c.next.join(', ') || 'finished' }}</td>
            <td>{{ c.values.proposed_amount }}</td>
            <td>
              @if (c.rewindable && canReopen()) {
                <button (click)="reopen(c, reason.value, amount.value)">Reopen from here</button>
              }
            </td>
          </tr>
        }
      </table>
    }
  `,
})
export class History {
  readonly request = input.required<HitlRequest>();
  readonly reopened = output<string>();

  private api = inject(ApiService);
  private auth = inject(AuthService);
  readonly checkpoints = signal<Checkpoint[]>([]);
  readonly error = signal('');

  canReopen() {
    return this.auth.user()?.role === 'ADMIN' && this.checkpoints().some((c) => c.rewindable);
  }

  load() {
    this.error.set('');
    this.api.history(this.request().thread_id).subscribe({
      next: (list) => this.checkpoints.set(list),
      error: () => this.error.set('Could not load the history.'),
    });
  }

  reopen(checkpoint: Checkpoint, reason: string, amount: string) {
    if (!reason.trim()) {
      this.error.set('Please enter a reason.');
      return;
    }
    const { thread_id } = this.request();
    this.api
      .rewind(thread_id, checkpoint.checkpoint_id, reason.trim(), amount ? Number(amount) : null)
      .subscribe({
        next: () => this.reopened.emit('Reopened. It needs approval again.'),
        error: (e: HttpErrorResponse) =>
          this.error.set(typeof e.error?.detail === 'string' ? e.error.detail : 'Could not reopen.'),
      });
  }
}
