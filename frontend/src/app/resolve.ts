// For a request whose outcome nobody confirmed. An admin checks the real service first.
import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, input, output, signal } from '@angular/core';
import { ApiService, HitlRequest } from './api.service';

@Component({
  selector: 'app-resolve',
  template: `
    <p class="alert">
      {{ waiting()
        ? 'The action service could not be reached, so nothing was sent. It will be tried again.'
        : request().execution_status === 'DEAD_LETTER'
          ? 'LangGate gave up: the action service could not be reached, so nothing was sent.'
          : 'The outcome is unknown. Check the payment or shipping service before choosing.' }}
    </p>
    <label>
      <span>{{ waiting() ? 'Why call it off' : 'What you checked' }}</span>
      <input #reason type="text" />
    </label>
    @if (waiting()) {
      @if (error()) {
        <p class="error">{{ error() }}</p>
      }
      <button [disabled]="busy()" (click)="send('NOT_DONE', reason.value, '')">Do not try again</button>
    } @else {
      <label>
        <span>Transaction reference</span>
        <input #reference type="text" placeholder="Needed if it was done" />
      </label>
      @if (error()) {
        <p class="error">{{ error() }}</p>
      }
      <button [disabled]="busy()" (click)="send('DONE', reason.value, reference.value)">
        It was done
      </button>
      <button [disabled]="busy()" (click)="send('NOT_DONE', reason.value, '')">
        It was not done
      </button>
      @if (request().retry?.by !== 'none') {
        <button [disabled]="busy()" (click)="send('RETRY', reason.value, '')">Try again safely</button>
        <p><small>"Try again" sends the same key, so the service must ignore keys it has handled.</small></p>
      }
      @if (request().retry?.reason; as why) {
        <p><small>{{ why }}</small></p>
      }
    }
  `,
})
export class Resolve {
  readonly request = input.required<HitlRequest>();
  readonly waiting = input(false);
  readonly done = output<string>();

  private api = inject(ApiService);
  readonly busy = signal(false);
  readonly error = signal('');

  send(outcome: 'DONE' | 'NOT_DONE' | 'RETRY', reason: string, reference: string) {
    if (!reason.trim()) {
      this.error.set('Please say what you checked.');
      return;
    }
    if (outcome === 'DONE' && !reference.trim()) {
      this.error.set('Enter the transaction reference.');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    this.api.resolve(this.request().id, outcome, reason.trim(), reference.trim()).subscribe({
      next: (res) => this.done.emit(res.status),
      error: (e: HttpErrorResponse) => {
        this.error.set(typeof e.error?.detail === 'string' ? e.error.detail : 'It did not work.');
        this.busy.set(false);
      },
    });
  }
}
