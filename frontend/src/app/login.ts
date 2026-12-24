import { Component, inject, signal } from '@angular/core';
import { AuthService } from './auth.service';

@Component({
  selector: 'app-login',
  template: `
    <form class="login" (submit)="submit($event, username.value, password.value)">
      <h1>LangGate</h1>
      <label><span>Username</span><input #username type="text" autocomplete="username" /></label>
      <label>
        <span>Password</span>
        <input #password type="password" autocomplete="current-password" />
      </label>
      @if (error()) {
        <p class="error">{{ error() }}</p>
      }
      <button type="submit">Sign in</button>
    </form>
  `,
})
export class Login {
  private auth = inject(AuthService);
  readonly error = signal('');

  submit(event: Event, username: string, password: string) {
    event.preventDefault();
    this.auth.login(username.trim(), password).subscribe({
      error: (e) =>
        this.error.set(
          e.status === 401
            ? 'Wrong username or password.'
            : e.status === 429
              ? 'Too many attempts. Try again in a few minutes.'
              : 'Cannot reach the server.',
        ),
    });
  }
}
