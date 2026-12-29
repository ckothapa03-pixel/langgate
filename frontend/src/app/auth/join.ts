// An invited person sees who invited them and their role, then sets their own password.
import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Field } from './fields';
import { linkToken, notice, problem } from './shared';
import { AuthShell } from './shell';

interface Invitation {
  email: string;
  role: string;
  organization: string;
}

@Component({
  selector: 'app-join',
  imports: [AuthShell, Field, RouterLink],
  template: `
    <app-auth-shell>
      <span class="badge big" aria-hidden="true">L</span>
      @if (invitation(); as invited) {
        <h1>Join {{ invited.organization }}</h1>
        <p class="lead">You've been invited to join this organization.</p>
        <div class="invited">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 20V5h9v15M14 10h5v10M3 20h18M8 8h3M8 12h3M8 16h3" /></svg>
          <b>{{ invited.organization }}</b>
          <span>Assigned role: <strong>{{ roleName(invited.role) }}</strong></span>
        </div>
        <form (submit)="submit($event, name.value(), first.value(), second.value())">
          <app-field #name label="Full name" placeholder="Enter your full name" autocomplete="name" />
          <app-field label="Work email" icon="lock" [start]="invited.email" [locked]="true" autocomplete="username" />
          <app-field #first label="Password" icon="lock" type="password" placeholder="Create a password" autocomplete="new-password" />
          <p class="hint">Use at least 12 characters.</p>
          <app-field #second label="Confirm password" icon="lock" type="password" placeholder="Re-enter your password" autocomplete="new-password" />
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          <button type="submit" class="cta" [disabled]="busy()">Accept invitation</button>
        </form>
      } @else {
        <h1>Accept your invitation</h1>
        @if (error()) {
          <p class="error" role="alert">{{ error() }}</p>
        }
      }
      <p class="switch">Already have an account? <a routerLink="/signin">Sign in</a></p>
      <p class="hint centre">Your access is managed by your organization administrator.</p>
    </app-auth-shell>
  `,
})
export class Join {
  private http = inject(HttpClient);
  private router = inject(Router);
  private token = linkToken();
  readonly invitation = signal<Invitation | null>(null);
  readonly error = signal('');
  readonly busy = signal(false);

  constructor() {
    if (!this.token) {
      this.error.set('Open the link in your invitation email to continue.');
      return;
    }
    this.http.post<Invitation>('/api/v1/auth/invitation', { token: this.token }).subscribe({
      next: (r) => this.invitation.set(r),
      error: (e) => this.error.set(problem(e)),
    });
  }

  roleName(role: string) {
    return role.charAt(0) + role.slice(1).toLowerCase().replace('_', ' ');
  }

  submit(event: Event, full_name: string, password: string, again: string) {
    event.preventDefault();
    if (!full_name.trim()) return this.error.set('Enter your full name.');
    if (password !== again) return this.error.set('The two passwords are different.');
    this.error.set('');
    this.busy.set(true);
    const body = { token: this.token, full_name, password };
    this.http.post<{ username: string; organization: string }>('/api/v1/auth/accept', body).subscribe({
      next: (r) => {
        notice.set(`You joined ${r.organization}. Sign in as ${r.username}.`);
        this.router.navigateByUrl('/signin');
      },
      error: (e) => {
        this.busy.set(false);
        this.error.set(problem(e));
      },
    });
  }
}
