import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';

// Shown once on the sign-in page after an account or organization is ready.
export const notice = signal('');

export function problem(error: HttpErrorResponse): string {
  const detail = error.error?.detail;
  if (typeof detail === 'string') return detail;
  return error.status === 422 ? 'Check every field and try again.' : 'Cannot reach the server.';
}

// An emailed link carries its token after the #, which is never sent to a server or its logs.
export function linkToken(): string {
  const token = location.hash.match(/^#token=([\w-]+)$/)?.[1] ?? '';
  if (token) history.replaceState(null, '', location.pathname);
  return token;
}

// Each button appears only when the server has been given the keys for it.
@Component({
  selector: 'app-providers',
  template: `
    @if (google() || github() || sso()) {
      <p class="or"><span>Or continue with</span></p>
      <div class="providers">
        @if (google()) {
          <a class="outline" href="/api/v1/auth/social/google/login">Google</a>
        }
        @if (github()) {
          <a class="outline" href="/api/v1/auth/social/github/login">GitHub</a>
        }
        @if (sso()) {
          <a class="outline wide" href="/api/v1/auth/oidc/login">Enterprise SSO</a>
        }
      </div>
    }
  `,
})
export class Providers {
  readonly google = signal(false);
  readonly github = signal(false);
  readonly sso = signal(false);

  constructor() {
    const http = inject(HttpClient);
    http.get<{ google: boolean; github: boolean }>('/api/v1/auth/social').subscribe({
      next: (r) => {
        this.google.set(r.google);
        this.github.set(r.github);
      },
      error: () => {},
    });
    http.get<{ enabled: boolean }>('/api/v1/auth/oidc').subscribe({ next: (r) => this.sso.set(r.enabled), error: () => {} });
  }
}
