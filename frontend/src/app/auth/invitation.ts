// For someone who has the invitation email but did not open its link directly.
import { Component, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Field } from './fields';
import { AuthShell } from './shell';

@Component({
  selector: 'app-invitation',
  imports: [AuthShell, Field, RouterLink],
  template: `
    <app-auth-shell>
      <span class="badge big" aria-hidden="true">L</span>
      <h1>Accept your invitation</h1>
      <p class="lead">Open the link in your invitation email, or paste it here.</p>
      <form (submit)="open($event, link.value())">
        <app-field #link label="Invitation link" icon="link" placeholder="Paste the link from the email" />
        @if (error()) {
          <p class="error" role="alert">{{ error() }}</p>
        }
        <button type="submit" class="cta">Continue</button>
      </form>
      <p class="switch">Already have an account? <a routerLink="/signin">Sign in</a></p>
    </app-auth-shell>
  `,
})
export class PasteInvitation {
  readonly error = signal('');

  open(event: Event, link: string) {
    event.preventDefault();
    const token = link.trim().match(/\/join#token=([\w-]+)$/)?.[1];
    if (!token) return this.error.set('That is not an invitation link. Copy the whole link from the email.');
    location.assign(`/join#token=${token}`); // this installation, whatever address was pasted
  }
}
