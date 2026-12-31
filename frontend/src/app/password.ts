// The signed-in user's own password and two-step login.
import { Component, inject, input, signal } from '@angular/core';
import { DomSanitizer, SafeUrl } from '@angular/platform-browser';
import { ApiService } from './api.service';
import { AuthService } from './auth.service';

@Component({
  selector: 'app-password',
  template: `
    @if (only() !== 'two-step') {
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
    }

    @if (only() !== 'password') {
    <section>
      <h2>Two-step login</h2>
      @if (auth.user()?.mfa_needed) {
        <p class="error">Your role needs two-step login. Set it up to continue.</p>
      }
      @if (mfaError()) {
        <p class="error">{{ mfaError() }}</p>
      }
      @if (codes().length) {
        <p class="message">Two-step login is on. Save these recovery codes now; they are shown only once.</p>
        <pre>{{ codes().join('\n') }}</pre>
        <button (click)="codes.set([])">I have saved them</button>
      } @else if (auth.user()?.mfa) {
        <p>On. You are asked for a code from your authenticator app when you sign in.</p>
        <form (submit)="turnOff($event, offPassword, offCode)">
          <label>
            <span>Password</span>
            <input #offPassword type="password" autocomplete="current-password" />
          </label>
          <label>
            <span>Code from the app or a recovery code</span>
            <input #offCode type="text" autocomplete="one-time-code" />
          </label>
          <button type="submit">Turn off</button>
        </form>
      } @else if (secret()) {
        <p>In your authenticator app, add an account and type this setup key:</p>
        <pre>{{ secret() }}</pre>
        <p><a [href]="url()">Open in an authenticator on this device</a></p>
        <form (submit)="turnOn($event, firstCode)">
          <label>
            <span>Code from the app</span>
            <input #firstCode type="text" inputmode="numeric" autocomplete="one-time-code" />
          </label>
          <button type="submit">Turn on</button>
        </form>
      } @else {
        <p>Adds a code from an authenticator app (Google or Microsoft Authenticator, for example) to your sign-in.</p>
        <form (submit)="start($event, onPassword)">
          <label>
            <span>Password</span>
            <input #onPassword type="password" autocomplete="current-password" />
          </label>
          <button type="submit">Set up</button>
        </form>
      }
    </section>
    }
  `,
})
export class Password {
  readonly only = input<'' | 'password' | 'two-step'>('');
  readonly auth = inject(AuthService);
  private api = inject(ApiService);
  readonly secret = signal('');
  private sanitizer = inject(DomSanitizer);
  readonly url = signal<SafeUrl>('');
  readonly codes = signal<string[]>([]);
  readonly mfaError = signal('');

  start(event: Event, password: HTMLInputElement) {
    event.preventDefault();
    this.mfaError.set('');
    this.api.mfaSetup(password.value).subscribe({
      next: (r) => {
        this.secret.set(r.secret);
        // Built by our server; Angular does not know the otpauth: scheme.
        this.url.set(this.sanitizer.bypassSecurityTrustUrl(r.url));
      },
      error: (e) => this.mfaFailed(e),
    });
  }

  turnOn(event: Event, code: HTMLInputElement) {
    event.preventDefault();
    this.mfaError.set('');
    this.auth.enableMfa(code.value.trim()).subscribe({
      next: (r) => {
        this.secret.set('');
        this.codes.set(r.recovery_codes);
      },
      error: (e) => this.mfaFailed(e),
    });
  }

  turnOff(event: Event, password: HTMLInputElement, code: HTMLInputElement) {
    event.preventDefault();
    this.mfaError.set('');
    this.auth.disableMfa(password.value, code.value.trim()).subscribe({ error: (e) => this.mfaFailed(e) });
  }

  private mfaFailed(e: { error?: { detail?: unknown } }) {
    this.mfaError.set(typeof e.error?.detail === 'string' ? e.error.detail : 'That did not work.');
  }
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
