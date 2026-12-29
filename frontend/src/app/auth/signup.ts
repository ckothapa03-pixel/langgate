import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Field } from './fields';
import { problem, Providers } from './shared';
import { AuthShell } from './shell';

@Component({
  selector: 'app-signup',
  imports: [AuthShell, Field, Providers, RouterLink],
  template: `
    <app-auth-shell>
      <span class="badge big" aria-hidden="true">L</span>
      <h1>Create your LangGate account</h1>
      <p class="lead">Secure and govern your AI agent operations.</p>

      @if (sent()) {
        <p class="message" role="status">Check your email. If that address can be used, we sent it a link that works for 24 hours.</p>
      } @else if (options()?.enabled === false) {
        <p class="message">Sign-up is closed here. Ask your administrator for an invitation.</p>
      } @else {
        <form (submit)="submit($event, name.value(), email.value(), first.value(), second.value(), terms.checked)">
          <app-field #name label="Full name" placeholder="Enter your full name" autocomplete="name" />
          <app-field #email label="Work email" icon="mail" type="email" placeholder="you@company.com" autocomplete="email" />
          <app-field #first label="Password" icon="lock" type="password" placeholder="Create a password" autocomplete="new-password" />
          <p class="hint">Use at least 12 characters.</p>
          <app-field #second label="Confirm password" icon="lock" type="password" placeholder="Re-enter your password" autocomplete="new-password" />
          <div class="agree">
            <input #terms type="checkbox" id="terms" />
            <span>
              <label for="terms">I agree to the</label>&ngsp;
              @if (options()?.terms_url; as url) {
                <a [href]="url" target="_blank" rel="noopener">Terms of Service</a>
              } @else {
                <label for="terms">Terms of Service</label>
              }
              &ngsp;<label for="terms" class="and">and</label>&ngsp;
              @if (options()?.privacy_url; as url) {
                <a [href]="url" target="_blank" rel="noopener">Privacy Policy</a>.
              } @else {
                <label for="terms">Privacy Policy.</label>
              }
            </span>
          </div>
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          <button type="submit" class="cta" [disabled]="busy()">Create account</button>
        </form>
        <app-providers />
      }

      <p class="switch">Already have an account? <a routerLink="/signin">Sign in</a></p>
      <p class="switch">Joining an organization? <a routerLink="/invitation">Accept invitation</a></p>
    </app-auth-shell>
  `,
})
export class SignUp {
  private http = inject(HttpClient);
  readonly options = signal<{ enabled: boolean; terms_url: string; privacy_url: string } | null>(null);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly sent = signal(false);

  constructor() {
    this.http
      .get<{ enabled: boolean; terms_url: string; privacy_url: string }>('/api/v1/auth/signup')
      .subscribe({ next: (r) => this.options.set(r), error: () => this.error.set('Cannot reach the server.') });
  }

  submit(event: Event, full_name: string, email: string, password: string, again: string, accept_terms: boolean) {
    event.preventDefault();
    if (password !== again) return this.error.set('The two passwords are different.');
    this.error.set('');
    this.busy.set(true);
    this.http.post('/api/v1/auth/signup', { full_name, email, password, accept_terms }).subscribe({
      next: () => this.sent.set(true),
      error: (e) => {
        this.busy.set(false);
        this.error.set(problem(e));
      },
    });
  }
}
