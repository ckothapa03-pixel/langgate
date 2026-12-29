// Step two of registration, reached from the emailed link (or from Google or GitHub).
import { HttpClient } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Field } from './fields';
import { linkToken, notice, problem } from './shared';
import { AuthShell } from './shell';

@Component({
  selector: 'app-organization',
  imports: [AuthShell, Field, RouterLink],
  template: `
    <app-auth-shell>
      @if (email()) {
        <p class="verified">✓ Email verified</p>
      }
      <span class="badge big" aria-hidden="true">L</span>
      <h1>Create your organization</h1>
      <p class="lead">Set up your private LangGate workspace.</p>

      @if (email()) {
        <form (submit)="submit($event, name.value(), slug.value(), type.value, size.value, workspace.value())">
          <app-field #name label="Organization name" icon="building" placeholder="Your company's name" autocomplete="organization" (typed)="suggest($event)" />
          <app-field #slug label="Organization slug" icon="link" placeholder="your-company" [start]="suggested()" (typed)="edited = true" />
          <label class="plain" for="type">Organization type</label>
          <select #type id="type">
            @for (option of types; track option) {
              <option>{{ option }}</option>
            }
          </select>
          <label class="plain" for="size">Team size</label>
          <select #size id="size">
            @for (option of sizes; track option) {
              <option>{{ option }}</option>
            }
          </select>
          <app-field #workspace label="Workspace name" icon="layers" start="Production" />
          @if (error()) {
            <p class="error" role="alert">{{ error() }}</p>
          }
          <button type="submit" class="cta" [disabled]="busy()">Create organization</button>
        </form>
      } @else if (error()) {
        <p class="error" role="alert">{{ error() }}</p>
      } @else {
        <p class="message">Checking your link…</p>
      }

      <p class="switch">Joining an existing organization? <a routerLink="/invitation">Accept invitation</a></p>
    </app-auth-shell>
  `,
})
export class CreateOrganization {
  private http = inject(HttpClient);
  private router = inject(Router);
  private token = linkToken();
  readonly types = ['Company', 'Startup', 'Agency', 'Non-profit', 'Education', 'Personal'];
  readonly sizes = ['1-10', '11-50', '51-200', '201-1000', '1000+'];
  readonly email = signal('');
  readonly suggested = signal('');
  readonly error = signal('');
  readonly busy = signal(false);
  edited = false; // once the slug is typed by hand, the name no longer changes it

  constructor() {
    if (!this.token) {
      this.error.set('Open the link in your confirmation email to continue.');
      return;
    }
    this.http.post<{ email: string }>('/api/v1/auth/verify/check', { token: this.token }).subscribe({
      next: (r) => this.email.set(r.email),
      error: (e) => this.error.set(problem(e)),
    });
  }

  suggest(name: string) {
    if (!this.edited) {
      this.suggested.set(name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 50));
    }
  }

  submit(event: Event, organization: string, slug: string, type: string, team_size: string, workspace: string) {
    event.preventDefault();
    this.error.set('');
    this.busy.set(true);
    const body = { token: this.token, organization, slug, type, team_size, workspace };
    this.http.post<{ username: string; organization: string }>('/api/v1/auth/verify', body).subscribe({
      next: (r) => {
        notice.set(`${r.organization} is ready. Sign in as ${r.username}.`);
        this.router.navigateByUrl('/signin');
      },
      error: (e) => {
        this.busy.set(false);
        this.error.set(problem(e));
      },
    });
  }
}
