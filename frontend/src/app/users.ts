// Team management, shown to admins only. The server enforces the same rule.
import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { ApiService, AuditEvent, Invitation, UserAccount } from './api.service';
import { AuthService } from './auth.service';
import { Heading, Menu, MenuItem, Nav } from './nav';
import { ask } from './ui/confirm';

const ITEMS: MenuItem[] = [
  { id: 'members', name: 'Members', hint: 'Find people and manage their access', icon: 'team' },
  { id: 'invitations', name: 'Invitations', hint: 'Pending, expired and revoked', icon: 'log' },
  { id: 'roles', name: 'Roles & permissions', hint: 'What each role can do', icon: 'shield' },
  { id: 'add', name: 'Add user', hint: 'Create an account yourself', icon: 'person' },
  { id: 'invite', name: 'Invite by email', hint: 'They choose their own password', icon: 'arrow' },
  { id: 'activity', name: 'Team activity', hint: 'Recent account changes', icon: 'chart' },
];

const PERMISSIONS = [
  { role: 'OPERATOR', can: 'Creates requests and views the queue. Cannot approve.' },
  { role: 'APPROVER', can: 'Views, creates and decides requests within the approver limits.' },
  { role: 'FINANCE_APPROVER', can: 'Everything an approver can, plus values above the finance threshold.' },
  { role: 'ADMIN', can: 'Everything, including team, policies, agents and the emergency stop.' },
  { role: 'AUDITOR', can: 'Reads requests, reports and the audit log. Changes nothing.' },
];
const PAGE = 25;

@Component({
  selector: 'app-users',
  imports: [Menu, Heading, DatePipe],
  template: `
    @if (!screen()) {
      <app-heading title="Team" />
      <app-menu base="team" [items]="items" />
    } @else {
      <app-heading [title]="title()" back="team" parent="Team" />
      @if (message()) {
        <p class="message" role="status">{{ message() }}</p>
      }
      @if (error()) {
        <p class="error" role="alert">{{ error() }}</p>
      }
      @if (link()) {
        <p class="message">Give this one-hour link to the person. It works once.<br /><code class="key">{{ link() }}</code></p>
      }

      @switch (screen()) {
        @case ('members') {
          <div class="toolbar">
            <input #q type="search" aria-label="Search members" placeholder="Search name or username" [value]="query()" (input)="query.set(q.value); page.set(0)" />
            <select #r aria-label="Filter by role" (change)="role.set(r.value); page.set(0)">
              <option value="">All roles</option>
              @for (name of roles; track name) {
                <option [value]="name" [selected]="name === role()">{{ name }}</option>
              }
            </select>
          </div>
          <div class="grid-scroll">
            <table>
              <thead><tr><th>Username</th><th>Name</th><th>Role</th><th>Status</th><th>Two-step</th><th></th></tr></thead>
              <tbody>
                @for (u of shown(); track u.username) {
                  <tr [class.changed]="u.username === member()">
                    <td>{{ u.username }}</td>
                    <td>{{ u.full_name }}</td>
                    <td>{{ u.role }}</td>
                    <td>{{ u.active ? 'Active' : 'Disabled' }}</td>
                    <td>{{ u.mfa ? 'On' : 'Off' }}</td>
                    <td><button [attr.aria-label]="'Manage ' + u.username" (click)="open(u)">Manage</button></td>
                  </tr>
                } @empty {
                  <tr><td colspan="6">No member matches.</td></tr>
                }
              </tbody>
            </table>
          </div>
          <div class="pager">
            <button [disabled]="page() === 0" (click)="page.set(page() - 1)">Previous</button>
            <span>{{ found().length }} members, page {{ page() + 1 }} of {{ pages() }}</span>
            <button [disabled]="page() + 1 >= pages()" (click)="page.set(page() + 1)">Next</button>
          </div>
          @if (selected(); as u) {
            <section class="slab" aria-label="Member actions">
              <h2>{{ u.username }}</h2>
              @if (isMe(u)) {
                <p>This is you. Change your own password and two-step login under Settings.</p>
              } @else {
                <label><span>Role</span>
                  <select #role2 [attr.aria-label]="'Role for ' + u.username" (change)="update(u, { role: role2.value })">
                    @for (name of roles; track name) {
                      <option [value]="name" [selected]="name === u.role">{{ name }}</option>
                    }
                  </select>
                </label>
                <div class="toolbar">
                  <button [class.reject]="u.active" (click)="toggle(u)">{{ u.active ? 'Disable access' : 'Enable access' }}</button>
                  <button [disabled]="!u.active" (click)="reset(u)">Send reset link</button>
                  @if (u.mfa) {
                    <button (click)="update(u, { reset_mfa: true })">Reset two-step</button>
                  }
                  @if (u.sso_linked) {
                    <button (click)="update(u, { reset_sso: true })">Unlink single sign-on</button>
                  }
                </div>
              }
            </section>
          }
        }
        @case ('invitations') {
          <div class="grid-scroll">
            <table>
              <thead><tr><th>Email</th><th>Role</th><th>Status</th><th>Expires</th><th></th></tr></thead>
              <tbody>
                @for (i of invitations(); track i.id) {
                  <tr>
                    <td>{{ i.email }}</td>
                    <td>{{ i.role }}</td>
                    <td>{{ i.status }}{{ i.resent && i.status === 'pending' ? ' (resent)' : '' }}</td>
                    <td>{{ i.expires_at * 1000 | date: 'd MMM, HH:mm' }}</td>
                    <td>
                      <button (click)="resend(i)">Resend</button>
                      @if (i.status === 'pending') {
                        <button class="reject" (click)="revoke(i)">Revoke</button>
                      }
                    </td>
                  </tr>
                } @empty {
                  <tr><td colspan="5">No open invitations. Accepted ones appear under Members.</td></tr>
                }
              </tbody>
            </table>
          </div>
        }
        @case ('roles') {
          <div class="grid-scroll">
            <table>
              <thead><tr><th>Role</th><th>Permissions</th></tr></thead>
              <tbody>
                @for (p of permissions; track p.role) {
                  <tr><td>{{ p.role }}</td><td class="wrap">{{ p.can }}</td></tr>
                }
              </tbody>
            </table>
          </div>
        }
        @case ('invite') {
          <form class="slab narrow" (submit)="invite($event, email.value, invitedRole.value)">
            <p>The link works once, for 24 hours.</p>
            <label><span>Email</span><input #email type="email" aria-label="Email address to invite" placeholder="name@company.com" autocomplete="off" /></label>
            <label><span>Role</span>
              <select #invitedRole aria-label="Invited person's role">
                @for (option of roles; track option) {
                  <option [value]="option">{{ option }}</option>
                }
              </select>
            </label>
            <button type="submit">Send invitation</button>
          </form>
        }
        @case ('add') {
          <form class="slab narrow" (submit)="add($event, name.value, secret.value, newRole.value)">
            <label><span>Username</span><input #name type="text" aria-label="New username" autocomplete="off" /></label>
            <label><span>First password</span><input #secret type="password" aria-label="New user's password" [placeholder]="rules().min_length + ' or more characters'" autocomplete="new-password" /></label>
            <label><span>Role</span>
              <select #newRole aria-label="New user's role">
                @for (option of roles; track option) {
                  <option [value]="option">{{ option }}</option>
                }
              </select>
            </label>
            <button type="submit">Add user</button>
          </form>
        }
        @case ('activity') {
          <div class="grid-scroll">
            <table>
              <thead><tr><th>Time</th><th>Event</th><th>By</th><th>About</th></tr></thead>
              <tbody>
                @for (e of activity(); track e.seq_id) {
                  <tr><td>{{ e.created_at | date: 'd MMM, HH:mm' }}</td><td>{{ e.event_type }}</td><td>{{ e.actor_id }}</td><td>{{ e.request_id }}</td></tr>
                } @empty {
                  <tr><td colspan="4">Nothing yet.</td></tr>
                }
              </tbody>
            </table>
          </div>
        }
      }
    }
  `,
})
export class Users {
  readonly rules = signal({ min_length: 12, email_required: false }); // the stricter rule until the server says
  private api = inject(ApiService);
  private auth = inject(AuthService);
  private nav = inject(Nav);
  readonly items = ITEMS;
  readonly permissions = PERMISSIONS;
  readonly roles = PERMISSIONS.map((p) => p.role);
  readonly screen = computed(() => this.nav.path()[1] ?? '');
  readonly title = computed(() => ITEMS.find((i) => i.id === this.screen())?.name ?? 'Team');
  readonly users = signal<UserAccount[]>([]);
  readonly invitations = signal<Invitation[]>([]);
  readonly activity = signal<(AuditEvent & { request_id?: string })[]>([]);
  readonly query = signal('');
  readonly role = signal('');
  readonly page = signal(0);
  readonly member = signal('');
  readonly message = signal('');
  readonly error = signal('');
  readonly link = signal('');

  readonly found = computed(() => {
    const q = this.query().trim().toLowerCase();
    return this.users().filter(
      (u) => (!this.role() || u.role === this.role()) && `${u.username} ${u.full_name ?? ''}`.toLowerCase().includes(q),
    );
  });
  readonly pages = computed(() => Math.max(1, Math.ceil(this.found().length / PAGE)));
  readonly shown = computed(() => this.found().slice(this.page() * PAGE, (this.page() + 1) * PAGE));
  readonly selected = computed(() => this.users().find((u) => u.username === this.member()));

  constructor() {
    this.api.passwordRules().subscribe({ next: (r) => this.rules.set(r), error: () => {} });
    effect(() => {
      const screen = this.screen();
      untracked(() => {
        this.clear();
        this.member.set('');
        this.load(screen);
      });
    });
  }

  private load(screen: string) {
    const error = (e: HttpErrorResponse) => this.failed(e);
    if (screen === 'members') this.api.users().subscribe({ next: (u) => this.users.set(u), error });
    if (screen === 'invitations') this.api.invitations().subscribe({ next: (i) => this.invitations.set(i), error });
    if (screen === 'activity') {
      this.api.auditLogs({ thread_id: 'users', order: 'desc', limit: 50 }).subscribe({ next: (r) => this.activity.set(r.body ?? []), error });
    }
  }

  isMe(user: UserAccount) {
    return user.username === this.auth.user()?.username;
  }

  open(user: UserAccount) {
    this.clear();
    this.member.set(user.username);
  }

  add(event: Event, username: string, password: string, role: string) {
    event.preventDefault();
    const form = event.target as HTMLFormElement;
    this.clear();
    this.api.createUser(username.trim(), password, role).subscribe({
      next: () => {
        form.reset();
        this.message.set(`Added ${username.trim()}.`);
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
      error: (e) => this.failed(e),
    });
  }

  async resend(invitation: Invitation) {
    if (!(await ask(`Send a new invitation to ${invitation.email}?`, 'Send'))) return;
    this.clear();
    this.api.resendInvitation(invitation.id).subscribe({
      next: (r) => {
        this.message.set(r.message);
        this.load('invitations');
      },
      error: (e) => this.failed(e),
    });
  }

  async revoke(invitation: Invitation) {
    if (!(await ask(`Revoke the invitation for ${invitation.email}?`, 'Revoke'))) return;
    this.clear();
    this.api.revokeInvitation(invitation.id).subscribe({
      next: () => {
        this.message.set('Invitation revoked.');
        this.load('invitations');
      },
      error: (e) => this.failed(e),
    });
  }

  async toggle(user: UserAccount) {
    if (user.active && !(await ask(`Disable ${user.username}? They are signed out at once.`, 'Disable access'))) return;
    this.update(user, { active: !user.active });
  }

  async reset(user: UserAccount) {
    if (!(await ask(`Make a password reset link for ${user.username}?`, 'Make link'))) return;
    this.clear();
    this.api.resetLink(user.username).subscribe({
      next: (r) => {
        this.link.set(r.link ?? '');
        this.message.set(r.sent ? `Reset link sent to ${user.username}.` : '');
      },
      error: (e) => this.failed(e),
    });
  }

  update(user: UserAccount, changes: { role?: string; active?: boolean; reset_mfa?: boolean; reset_sso?: boolean }) {
    this.clear();
    this.api.updateUser(user.username, changes).subscribe({
      next: () => {
        this.message.set(`Updated ${user.username}.`);
        this.load('members');
      },
      error: (e) => {
        this.failed(e);
        this.load('members'); // put the dropdown back to the saved value
      },
    });
  }

  private clear() {
    this.message.set('');
    this.error.set('');
    this.link.set('');
  }

  private failed(error: HttpErrorResponse) {
    this.error.set(
      error.status === 422 && typeof error.error?.detail !== 'string'
        ? `Use ${this.rules().email_required ? 'an email address' : 'at least 3 lowercase letters or numbers'} for the name, and a password of ${this.rules().min_length} or more characters.`
        : (error.error?.detail ?? 'Could not reach the server.'),
    );
  }
}
