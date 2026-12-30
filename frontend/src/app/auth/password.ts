// Asking for a reset link, and choosing a new password from it.
import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Field } from './fields';
import { linkToken, notice, problem } from './shared';
import { AuthShell } from './shell';

@Component({
  selector: 'app-forgot',
  imports: [AuthShell, Field, RouterLink],
  template: `
    <app-auth-shell>
      <span class="badge big" aria-hidden="true">L</span>
      <h1>Forgot your password?</h1>
      <p class="lead">We will email you a link to choose a new one.</p>
      @if (sent()) {
        <p class="message" role="status">If that address has an account, we sent it a link that works for 1 hour.</p>
      } @else {
        <form (submit)="submit($event, email.value())">
          <app-field #email label="Work email" icon="mail" type="email" placeholder="you@company.com" autocomplete="email" />
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          <button type="submit" class="cta">Send the link</button>
        </form>
      }
      <p class="switch">Remembered it? <a routerLink="/signin">Sign in</a></p>
    </app-auth-shell>
  `,
})
export class ForgotPassword {
  private http = inject(HttpClient);
  readonly sent = signal(false);
  readonly error = signal('');

  submit(event: Event, email: string) {
    event.preventDefault();
    this.error.set('');
    this.http.post('/api/v1/auth/forgot', { email }).subscribe({
      next: () => this.sent.set(true),
      error: (e) => this.error.set(problem(e)),
    });
  }
}

@Component({
  selector: 'app-reset',
  imports: [AuthShell, Field, RouterLink],
  template: `
    <app-auth-shell>
      <span class="badge big" aria-hidden="true">L</span>
      <h1>Choose a new password</h1>
      <p class="lead">This signs you out everywhere else.</p>
      @if (token) {
        <form (submit)="submit($event, first.value(), second.value())">
          <app-field #first label="New password" icon="lock" type="password" autocomplete="new-password" />
          <p class="hint">Use at least 12 characters.</p>
          <app-field #second label="Confirm password" icon="lock" type="password" autocomplete="new-password" />
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          <button type="submit" class="cta">Save password</button>
        </form>
      } @else {
        <p class="error" role="alert">Open the link in your email to continue.</p>
      }
      <p class="switch">Need another link? <a routerLink="/forgot">Ask again</a></p>
    </app-auth-shell>
  `,
})
export class ResetPassword {
  private http = inject(HttpClient);
  private router = inject(Router);
  readonly token = linkToken();
  readonly error = signal('');

  submit(event: Event, password: string, again: string) {
    event.preventDefault();
    if (password !== again) return this.error.set('The two passwords are different.');
    this.error.set('');
    this.http.post('/api/v1/auth/reset', { token: this.token, password }).subscribe({
      next: () => {
        notice.set('Your password was changed. Sign in with the new one.');
        this.router.navigateByUrl('/signin');
      },
      error: (e) => this.error.set(problem(e)),
    });
  }
}
