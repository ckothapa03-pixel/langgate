// Creates a request from real details, or from a customer's message.
import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, output, signal } from '@angular/core';
import { Observable } from 'rxjs';
import { ApiService } from './api.service';

type Kind = 'refund' | 'replacement' | 'visit' | 'message';

@Component({
  selector: 'app-new-request',
  template: `
    <form class="panel new" (submit)="submit($event)">
      <div class="tabs" role="group" aria-label="Request type">
        @for (k of kinds; track k.id) {
          <button type="button" [class.on]="kind() === k.id" (click)="choose(k.id)">{{ k.name }}</button>
        }
      </div>

      @switch (kind()) {
        @case ('message') {
          <label class="wide">
            <span>Customer message</span>
            <textarea name="complaint" rows="3" placeholder="Paste what the customer wrote, with the order number"></textarea>
          </label>
          <div class="fields">
            <label><span>Order number (optional)</span><input name="order" type="text" maxlength="64" /></label>
          </div>
        }
        @default {
          <div class="fields">
            <label><span>Order number</span><input name="order" type="text" required maxlength="64" /></label>
            @if (kind() === 'refund') {
              <label><span>Refund amount (INR)</span><input name="amount" type="number" step="0.01" min="0.01" max="50000" required /></label>
            }
            @if (kind() === 'replacement') {
              <label><span>Part to send</span><input name="part" type="text" required /></label>
            }
            @if (kind() === 'visit') {
              <label><span>Visit date</span><input name="date" type="date" required /></label>
              <label><span>Customer name</span><input name="name" type="text" required /></label>
              <label><span>Customer email</span><input name="email" type="email" required /></label>
              <label><span>Parts to bring</span><input name="parts" type="text" placeholder="Separate with commas" required /></label>
            }
          </div>
        }
      }

      @if (error()) {
        <p class="error">{{ error() }}</p>
      }
      <button type="submit" class="primary" [disabled]="busy()">
        {{ busy() ? 'Sending...' : 'Send for approval' }}
      </button>
    </form>
  `,
})
export class NewRequest {
  readonly created = output<void>();
  private api = inject(ApiService);
  readonly kinds: { id: Kind; name: string }[] = [
    { id: 'refund', name: 'Refund' },
    { id: 'replacement', name: 'Replacement part' },
    { id: 'visit', name: 'Service visit' },
    { id: 'message', name: 'From a message' },
  ];
  readonly kind = signal<Kind>('refund');
  readonly busy = signal(false);
  readonly error = signal('');

  choose(kind: Kind) {
    this.kind.set(kind);
    this.error.set('');
  }

  submit(event: Event) {
    event.preventDefault();
    const data = new FormData(event.target as HTMLFormElement);
    const text = (name: string) => String(data.get(name) ?? '').trim();
    const call = this.call(text);
    if (!call) return;
    this.busy.set(true);
    this.error.set('');
    call.subscribe({
      next: () => this.created.emit(),
      error: (e: HttpErrorResponse) => {
        const detail = e.error?.detail;
        // Rule and order checks answer with a list of { field, error }.
        const rules = Array.isArray(detail) ? detail.map((d) => d.error).filter(Boolean).join('. ') : '';
        this.error.set(typeof detail === 'string' ? detail : rules || 'Check the details and try again.');
        this.busy.set(false);
      },
    });
  }

  private call(text: (name: string) => string): Observable<unknown> | null {
    switch (this.kind()) {
      case 'message':
        if (text('complaint').length < 10) {
          this.error.set('Paste the message first (at least 10 characters).');
          return null;
        }
        return this.api.startFromComplaint(text('complaint'), text('order').trim());
      case 'refund':
        return this.api.startRefund(text('order'), Number(text('amount')));
      case 'replacement':
        return this.api.startReplacement(text('order'), text('part'));
      case 'visit':
        return this.api.startVisit({
          order_id: text('order'),
          visit_date: text('date'),
          contact_name: text('name'),
          contact_email: text('email'),
          parts: text('parts').split(',').map((p) => p.trim()).filter(Boolean),
        });
    }
  }
}
