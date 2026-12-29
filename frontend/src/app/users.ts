// User management, shown to admins only. The server enforces the same rule.
import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, OnInit, signal } from '@angular/core';
import { ApiService, UserAccount } from './api.service';
import { AuthService } from './auth.service';

@Component({
  selector: 'app-users',
  template: `
    <section>
      <h2>Users</h2>
      @if (message()) {
        <p class="message">{{ message() }}</p>
      }
      @if (error()) {
        <p class="error">{{ error() }}</p>
      }

      <table>
        <tr>
          <th>Username</th>
          <th>Role</th>
          <th>Status</th>
          <th>New password</th>
          <th>Two-step login</th>
        </tr>
        @for (u of users(); track u.username) {
          <tr>
            <td>{{ u.username }}</td>
            <td>
              <select #role [attr.aria-label]="'Role for ' + u.username" [disabled]="isMe(u)" (change)="update(u, { role: role.value })">
                @for (name of roles; track name) {
                  <option [value]="name" [selected]="name === u.role">{{ name }}</option>
                }
              </select>
            </td>
            <td>
              {{ u.active ? 'Active' : 'Disabled' }}
              @if (!isMe(u)) {
                <button (click)="update(u, { active: !u.active })">
                  {{ u.active ? 'Disable' : 'Enable' }}
                </button>
              }
            </td>
            <td>
              <input #pw type="password" [attr.aria-label]="'New password for ' + u.username" autocomplete="new-password" />
              <button (click)="update(u, { password: pw.value }); pw.value = ''">Reset</button>
            </td>
            <td>
              {{ u.mfa ? 'On' : 'Off' }}
              @if (u.mfa && !isMe(u)) {
                <button (click)="update(u, { reset_mfa: true })">Reset two-step</button>
              }
              @if (u.sso_linked && !isMe(u)) {
                <button (click)="update(u, { reset_sso: true })">Unlink single sign-on</button>
              }
            </td>
          </tr>
        }
      </table>

      <h2>Invite by email</h2>
      <p>They choose their own password from a link that works once, for 24 hours.</p>
      <form class="toolbar" (submit)="invite($event, email.value, invitedRole.value)">
        <input #email type="email" aria-label="Email address to invite" placeholder="name@company.com" autocomplete="off" />
        <select #invitedRole aria-label="Invited person's role">
          @for (option of roles; track option) {
            <option [value]="option">{{ option }}</option>
          }
        </select>
        <button type="submit">Send invitation</button>
      </form>

      <h2>Add a user</h2>
      <form class="toolbar" (submit)="add($event, name.value, secret.value, newRole.value)">
        <input #name type="text" aria-label="New username" placeholder="username" autocomplete="off" />
        <input #secret type="password" aria-label="New user's password" placeholder="password (8+)" autocomplete="new-password" />
        <select #newRole aria-label="New user's role">
          @for (option of roles; track option) {
            <option [value]="option">{{ option }}</option>
          }
        </select>
        <button type="submit">Add user</button>
      </form>
    </section>
  `,
})
export class Users implements OnInit {
  private api = inject(ApiService);
  private auth = inject(AuthService);
  readonly roles = ['OPERATOR', 'APPROVER', 'FINANCE_APPROVER', 'ADMIN', 'AUDITOR'];
  readonly users = signal<UserAccount[]>([]);
  readonly message = signal('');
  readonly error = signal('');

  ngOnInit() {
    this.load();
  }

  isMe(user: UserAccount) {
    return user.username === this.auth.user()?.username;
  }

  load() {
    this.api.users().subscribe({ next: (u) => this.users.set(u), error: (e) => this.failed(e) });
  }

  add(event: Event, username: string, password: string, role: string) {
    event.preventDefault();
    const form = event.target as HTMLFormElement;
    this.clear();
    this.api.createUser(username.trim(), password, role).subscribe({
      next: () => {
        form.reset();
        this.message.set(`Added ${username.trim()}.`);
        this.load();
      },
      error: (e) => this.failed(e),
    });
  }

  invite(event: Event, email: string, role: string) {
    event.preventDefault();
    const form = event.target as HTMLFormElement;
    this.clear();
    this.api.invite(email.trim(), role).subscribe({
      next: (r) => {
        form.reset();
        this.message.set(r.message);
      },
      error: (e) => this.error.set(typeof e.error?.detail === 'string' ? e.error.detail : 'Could not send it.'),
    });
  }

  update(user: UserAccount, changes: { role?: string; active?: boolean; password?: string; reset_mfa?: boolean; reset_sso?: boolean }) {
    this.clear();
    if (changes.password !== undefined && changes.password.length < 8) {
      this.error.set('A password needs at least 8 characters.');
      return;
    }
    this.api.updateUser(user.username, changes).subscribe({
      next: () => {
        this.message.set(`Updated ${user.username}.`);
        this.load();
      },
      error: (e) => {
        this.failed(e);
        this.load(); // put the dropdown back to the saved value
      },
    });
  }

  private clear() {
    this.message.set('');
    this.error.set('');
  }

  private failed(error: HttpErrorResponse) {
    this.error.set(
      error.status === 422 && typeof error.error?.detail !== 'string'
        ? 'Use 3 to 32 lowercase letters or numbers, and a password of 8+ characters.'
        : (error.error?.detail ?? 'Could not reach the server.'),
    );
  }
}
