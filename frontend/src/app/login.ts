import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { AuthService } from './auth.service';

@Component({
  selector: 'app-login',
  template: `
    <div class="door">
    <div class="pitch">
      <span class="boom big" aria-hidden="true"></span>
      <h1>LangGate</h1>
      <p>Refunds, replacements and visits wait here until a person lets them through.</p>
    </div>
    <form class="login" (submit)="submit($event, username.value, password.value, code.value)">
      <h2>Sign in</h2>
      <label><span>Username</span><input #username type="text" autocomplete="username" /></label>
      <label>
        <span>Password</span>
        <input #password type="password" autocomplete="current-password" />
      </label>
      <label [hidden]="!askCode()">
        <span>Code</span>
        <input #code type="text" inputmode="numeric" autocomplete="one-time-code" placeholder="6 digits or recovery code" />
      </label>
      @if (error()) {
        <p class="error">{{ error() }}</p>
      }
      <button type="submit" class="primary">Sign in</button>
      @if (sso()) {
        <a href="/api/v1/auth/oidc/login">Sign in with single sign-on</a>
      }
    </form>
    </div>
  `,
})
export class Login {
  private auth = inject(AuthService);
  readonly error = signal(
    new URLSearchParams(location.search).has('sso_error')
      ? 'Single sign-on did not work. Ask an admin to check your account.'
      : '',
  );
  readonly sso = signal(false);

  readonly askCode = signal(false);

  constructor() {
    inject(HttpClient)
      .get<{ enabled: boolean }>('/api/v1/auth/oidc')
      .subscribe({ next: (r) => this.sso.set(r.enabled), error: () => this.sso.set(false) });
  }

  submit(event: Event, username: string, password: string, code: string) {
    event.preventDefault();
    this.auth.login(username.trim(), password, code.trim()).subscribe({
      error: (e) => {
        // The server asks for a code only after the password was right.
        const detail = String(e.error?.detail ?? '');
        if (e.status === 401 && detail.includes('code')) {
          this.askCode.set(true);
          this.error.set(detail + '.');
          return;
        }
        this.error.set(
          e.status === 401
            ? 'Wrong username or password.'
            : e.status === 429
              ? 'Too many attempts. Try again in a few minutes.'
              : 'Cannot reach the server.',
        );
      },
    });
  }
}
