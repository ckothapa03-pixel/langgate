// Lets the signed-in user change their own password.
import { Component, inject, signal } from '@angular/core';
import { AuthService } from './auth.service';

@Component({
  selector: 'app-password',
  template: `
    <section>
      <h2>Change password</h2>
      @if (message()) {
        <p class="message">{{ message() }}</p>
      }
      @if (error()) {
        <p class="error">{{ error() }}</p>
      }
      <form (submit)="save($event, current, next, again)">
        <label>
          <span>Current password</span>
          <input #current type="password" autocomplete="current-password" />
        </label>
        <label>
          <span>New password (12 or more)</span>
          <input #next type="password" autocomplete="new-password" />
        </label>
        <label>
          <span>New password again</span>
          <input #again type="password" autocomplete="new-password" />
        </label>
        <button type="submit">Save</button>
      </form>
    </section>
  `,
})
export class Password {
  private auth = inject(AuthService);
  readonly message = signal('');
  readonly error = signal('');

  save(event: Event, current: HTMLInputElement, next: HTMLInputElement, again: HTMLInputElement) {
    event.preventDefault();
    this.message.set('');
    this.error.set('');
    if (next.value.length < 12) return this.error.set('Use at least 12 characters.');
    if (next.value !== again.value) return this.error.set('The new passwords do not match.');
    this.auth.changePassword(current.value, next.value).subscribe({
      next: () => {
        current.value = next.value = again.value = '';
        this.message.set('Password changed. Your other sessions are signed out.');
      },
      error: (e) =>
        this.error.set(
          typeof e.error?.detail === 'string' ? e.error.detail : 'Could not change the password.',
        ),
    });
  }
}
