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
    @switch (mode()) {
      @case ('signin') {
        <form class="login" (submit)="submit($event, username.value, password.value, code.value)">
          <h2>Sign in</h2>
          <label><span>Username or work email</span><input #username type="text" autocomplete="username" /></label>
          <label>
            <span>Password</span>
            <input #password type="password" autocomplete="current-password" />
          </label>
          <label [hidden]="!askCode()">
            <span>Code</span>
            <input #code type="text" inputmode="numeric" autocomplete="one-time-code" placeholder="6 digits or recovery code" />
          </label>
          @if (message()) {
            <p class="message" role="status">{{ message() }}</p>
          }
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          <button type="submit" class="primary">Sign in</button>
          @if (sso()) {
            <a href="/api/v1/auth/oidc/login">Sign in with single sign-on</a>
          }
          @if (signup()?.enabled) {
            <button type="button" (click)="show('create')">Create an organization</button>
          }
        </form>
      }
      @case ('create') {
        <form class="login" (submit)="create($event, { full_name: name.value, email: email.value,
              organization: org.value, password: first.value, accept_terms: terms.checked }, second.value)">
          <h2>Create an organization</h2>
          <label><span>Your full name</span><input #name type="text" autocomplete="name" /></label>
          <label><span>Work email</span><input #email type="email" autocomplete="email" /></label>
          <label><span>Organization name</span><input #org type="text" autocomplete="organization" /></label>
          <label><span>Password</span><input #first type="password" autocomplete="new-password" /></label>
          <label><span>Password again</span><input #second type="password" autocomplete="new-password" /></label>
          <label class="tick">
            <input #terms type="checkbox" />
            <span>I accept the terms of use and privacy policy</span>
          </label>
          @if (signup()?.terms_url) {
            <a [href]="signup()!.terms_url" target="_blank" rel="noopener">Read the terms of use</a>
          }
          @if (signup()?.privacy_url) {
            <a [href]="signup()!.privacy_url" target="_blank" rel="noopener">Read the privacy policy</a>
          }
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          <button type="submit" class="primary" [disabled]="busy()">Send confirmation email</button>
          <button type="button" (click)="show('signin')">Back to sign in</button>
        </form>
      }
      @case ('verify') {
        <form class="login" (submit)="verify($event)">
          <h2>Confirm your email</h2>
          <p>This creates your organization and makes you its admin.</p>
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          <button type="submit" class="primary" [disabled]="busy()">Confirm and create</button>
          <button type="button" (click)="show('signin')">Back to sign in</button>
        </form>
      }
      @case ('join') {
        <form class="login" (submit)="join($event, first.value, second.value)">
          <h2>Accept your invitation</h2>
          <p>Choose a password. You will sign in with the email address that was invited.</p>
          <label><span>Password</span><input #first type="password" autocomplete="new-password" /></label>
          <label><span>Password again</span><input #second type="password" autocomplete="new-password" /></label>
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          <button type="submit" class="primary" [disabled]="busy()">Join</button>
          <button type="button" (click)="show('signin')">Back to sign in</button>
        </form>
      }
    }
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

  private http = inject(HttpClient);
  private token = '';
  readonly mode = signal<'signin' | 'create' | 'verify' | 'join'>('signin');
  readonly signup = signal<{ enabled: boolean; terms_url: string; privacy_url: string } | null>(null);
  readonly message = signal('');
  readonly busy = signal(false);

  constructor() {
    // An emailed link carries its token after the #, which is never sent to a server log.
    const link = location.hash.match(/^#(verify|join)=([\w-]+)$/);
    if (link) {
      this.mode.set(link[1] as 'verify' | 'join');
      this.token = link[2];
      history.replaceState(null, '', location.pathname);
    }
    this.http
      .get<{ enabled: boolean }>('/api/v1/auth/oidc')
      .subscribe({ next: (r) => this.sso.set(r.enabled), error: () => this.sso.set(false) });
    this.http
      .get<{ enabled: boolean; terms_url: string; privacy_url: string }>('/api/v1/auth/signup')
      .subscribe({ next: (r) => this.signup.set(r), error: () => this.signup.set(null) });
  }

  show(mode: 'signin' | 'create') {
    this.error.set('');
    this.message.set('');
    this.mode.set(mode);
  }

  create(event: Event, body: Record<string, string | boolean>, again: string) {
    event.preventDefault();
    if (body['password'] !== again) return this.error.set('The two passwords are different.');
    this.send('/api/v1/auth/signup', body, () => {
      this.mode.set('signin');
      this.message.set('Check your email. If that address can be used, we sent it a link.');
    });
  }

  verify(event: Event) {
    event.preventDefault();
    this.send('/api/v1/auth/verify', { token: this.token }, (r) => this.ready(r));
  }

  join(event: Event, password: string, again: string) {
    event.preventDefault();
    if (password !== again) return this.error.set('The two passwords are different.');
    this.send('/api/v1/auth/accept', { token: this.token, password }, (r) => this.ready(r));
  }

  private ready(account: { username: string; organization: string }) {
    this.mode.set('signin');
    this.message.set(`Done. Sign in to ${account.organization} as ${account.username}.`);
  }

  private send(url: string, body: unknown, done: (result: { username: string; organization: string }) => void) {
    this.error.set('');
    this.busy.set(true);
    this.http.post<{ username: string; organization: string }>(url, body).subscribe({
      next: (result) => {
        this.busy.set(false);
        done(result);
      },
      error: (e) => {
        this.busy.set(false);
        const detail = e.error?.detail;
        this.error.set(
          typeof detail === 'string'
            ? detail
            : e.status === 422
              ? 'Fill in every field and try again.'
              : 'Cannot reach the server.',
        );
      },
    });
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
