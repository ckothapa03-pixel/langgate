// The access token stays in memory. The refresh token is an HttpOnly cookie
// that JavaScript cannot read.
import { HttpClient, HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { computed, inject, Injectable, signal } from '@angular/core';
import { catchError, finalize, Observable, shareReplay, switchMap, tap, throwError } from 'rxjs';

interface Session {
  access_token: string;
  user: { username: string; role: string; mfa: boolean; mfa_needed: boolean };
}

@Injectable({ providedIn: 'root' })
export class AuthService {
  private http = inject(HttpClient);
  private refreshing?: Observable<Session>;

  token = '';
  readonly user = signal<Session['user'] | null>(null);
  readonly canDecide = computed(() => ['APPROVER', 'FINANCE_APPROVER', 'ADMIN'].includes(this.user()?.role ?? ''));
  readonly canStart = computed(() => this.canDecide() || this.user()?.role === 'OPERATOR');

  readonly canAudit = computed(() => ['ADMIN', 'AUDITOR'].includes(this.user()?.role ?? ''));

  login(username: string, password: string, code = '') {
    return this.http
      .post<Session>('/api/v1/auth/login', { username, password, code })
      .pipe(tap((s) => this.save(s)));
  }

  changePassword(current_password: string, new_password: string) {
    return this.http
      .post<Session>('/api/v1/users/me/password', { current_password, new_password })
      .pipe(tap((s) => this.save(s)));
  }

  enableMfa(code: string) {
    return this.http
      .post<Session & { recovery_codes: string[] }>('/api/v1/users/me/mfa/enable', { code })
      .pipe(tap((s) => this.save(s)));
  }

  disableMfa(password: string, code: string) {
    return this.http
      .post<Session>('/api/v1/users/me/mfa/disable', { password, code })
      .pipe(tap((s) => this.save(s)));
  }

  // Shared, so several failed requests trigger only one refresh.
  refresh() {
    return (this.refreshing ??= this.http.post<Session>('/api/v1/auth/refresh', {}).pipe(
      tap((s) => this.save(s)),
      finalize(() => (this.refreshing = undefined)),
      shareReplay(1),
    ));
  }

  restore() {
    this.refresh().subscribe({ error: () => this.clear() });
  }

  logout() {
    this.http.post('/api/v1/auth/logout', {}).subscribe();
    this.clear();
  }

  clear() {
    this.token = '';
    this.user.set(null);
  }

  private save(session: Session) {
    this.token = session.access_token;
    this.user.set(session.user);
  }
}

// Adds the token to every request and renews it once when it has expired.
export const authInterceptor: HttpInterceptorFn = (req, next) => {
  if (req.url.startsWith('/api/v1/auth/')) return next(req);

  const auth = inject(AuthService);
  const signed = () => req.clone({ setHeaders: { Authorization: `Bearer ${auth.token}` } });

  return next(signed()).pipe(
    catchError((error: HttpErrorResponse) => {
      if (error.status !== 401) return throwError(() => error);
      return auth.refresh().pipe(
        catchError((refreshError) => {
          auth.clear();
          return throwError(() => refreshError);
        }),
        switchMap(() => next(signed())),
      );
    }),
  );
};
