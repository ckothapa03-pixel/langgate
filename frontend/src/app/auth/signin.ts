import { Component, inject, OnDestroy, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { AuthService } from '../auth.service';
import { Field } from './fields';
import { notice, Providers } from './shared';
import { AuthShell } from './shell';

const PROVIDER_ERRORS: Record<string, string> = {
  no_account: 'No account uses that email. Ask your administrator for an invitation.',
  two_step: 'This account uses two-step login. Sign in with your password and code.',
  '1': 'That sign-in did not work. Ask an admin to check your account.',
};

@Component({
  selector: 'app-signin',
  imports: [AuthShell, Field, Providers, RouterLink],
  template: `
    <app-auth-shell>
      <span class="badge big" aria-hidden="true">L</span>
      <h1>Sign in to LangGate</h1>
      <p class="lead">Secure and govern your AI agent operations.</p>
      @if (notice()) {
        <p class="message" role="status">{{ notice() }}</p>
      }
      <form (submit)="submit($event, username.value(), password.value(), code.value())">
        <app-field #username label="Username or work email" icon="mail" placeholder="you@company.com" autocomplete="username" />
        <app-field #password label="Password" icon="lock" type="password" autocomplete="current-password" />
        <app-field #code label="Code" icon="lock" placeholder="6 digits or recovery code" autocomplete="one-time-code" [hidden]="!askCode()" />
        @if (error()) {
          <p class="error" role="alert">{{ error() }}</p>
        }
        <a class="forgot" routerLink="/forgot">Forgot password?</a>
        <button type="submit" class="cta">Sign in</button>
      </form>
      <app-providers />
      <p class="switch">New to LangGate? <a routerLink="/signup">Create an account</a></p>
      <p class="switch">Joining an organization? <a routerLink="/invitation">Accept invitation</a></p>
    </app-auth-shell>
  `,
})
export class SignIn implements OnDestroy {
  private auth = inject(AuthService);
  readonly notice = notice;
  readonly askCode = signal(false);
  readonly error = signal(PROVIDER_ERRORS[new URLSearchParams(location.search).get('sso_error') ?? ''] ?? '');

  ngOnDestroy() {
    notice.set('');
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
