// Settings: choices first, then one screen at a time.
import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, effect, inject, output, signal, untracked } from '@angular/core';
import { ApiService, Session } from './api.service';
import { AuthService } from './auth.service';
import { Heading, Menu, MenuItem, Nav } from './nav';
import { Password } from './password';
import { ask } from './ui/confirm';

const PERSONAL: MenuItem[] = [
  { id: 'profile', name: 'Profile', hint: 'Your name and role', icon: 'person' },
  { id: 'password', name: 'Change password', hint: 'Signs out your other sessions', icon: 'lock' },
  { id: 'two-step', name: 'Two-step verification', hint: 'Authenticator app and recovery codes', icon: 'shield' },
  { id: 'sessions', name: 'Active sessions', hint: 'Where you are signed in', icon: 'layers' },
];
const ORGANIZATION: MenuItem[] = [
  { id: 'organization', name: 'Organization details', hint: 'Name and workspace', icon: 'home' },
  { id: 'team', name: 'Team access', hint: 'Members, invitations and roles', icon: 'team', to: ['team'] },
  { id: 'keys', name: 'Agent API keys', hint: 'Keys your agents use to send actions', icon: 'edit', to: ['agents', 'keys'] },
];

@Component({
  selector: 'app-settings',
  imports: [Menu, Heading, Password, DatePipe],
  template: `
    @switch (screen()) {
      @case ('') {
        <app-heading title="Settings" />
        <h2>Personal</h2>
        <app-menu base="settings" [items]="personal" />
        @if (admin()) {
          <h2>Organization</h2>
          <app-menu base="settings" [items]="organization" />
        }
      }
      @default {
        <app-heading [title]="title()" back="settings" parent="Settings" />
        @if (message()) {
          <p class="message" role="status">{{ message() }}</p>
        }
        @if (error()) {
          <p class="error" role="alert">{{ error() }}</p>
        }
        @switch (screen()) {
          @case ('profile') {
            <form class="slab narrow" (submit)="saveName($event, full.value)">
              <label><span>Username</span><input type="text" [value]="auth.user()?.username" readonly /></label>
              <label><span>Role</span><input type="text" [value]="auth.user()?.role" readonly /></label>
              <label><span>Full name</span><input #full type="text" maxlength="120" [value]="name()" autocomplete="name" /></label>
              <button type="submit">Save name</button>
            </form>
          }
          @case ('password') {
            <app-password only="password" />
          }
          @case ('two-step') {
            <app-password only="two-step" />
          }
          @case ('security') {
            <app-password />
            <p><button class="link" (click)="nav.go('settings', 'sessions')">See where you are signed in</button></p>
          }
          @case ('sessions') {
            <div class="grid-scroll">
              <table>
                <thead><tr><th>Device</th><th>IP address</th><th>Last active</th><th></th></tr></thead>
                <tbody>
                  @for (s of sessions(); track s.id) {
                    <tr>
                      <td class="wrap">{{ s.device || 'Unknown device' }}</td>
                      <td>{{ s.ip }}</td>
                      <td>{{ s.last_seen * 1000 | date: 'd MMM, HH:mm' }}</td>
                      <td>
                        @if (s.current) {
                          This session
                        } @else {
                          <button class="reject" (click)="end(s)">Sign out this session</button>
                        }
                      </td>
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          }
          @case ('organization') {
            @if (admin()) {
              <form class="slab narrow" (submit)="saveOrg($event, org.value, space.value)">
                <label><span>Organization name</span><input #org type="text" maxlength="120" [value]="orgName()" /></label>
                <label><span>Workspace</span><input #space type="text" maxlength="80" [value]="workspace()" /></label>
                <button type="submit">Save organization</button>
              </form>
            }
          }
        }
      }
    }
  `,
})
export class Settings {
  readonly auth = inject(AuthService);
  readonly nav = inject(Nav);
  private api = inject(ApiService);
  readonly renamed = output<void>();
  readonly personal = PERSONAL;
  readonly organization = ORGANIZATION;
  readonly admin = computed(() => this.auth.user()?.role === 'ADMIN');
  readonly screen = computed(() => (this.nav.path()[0] === 'security' ? 'security' : (this.nav.path()[1] ?? '')));
  readonly title = computed(
    () =>
      this.screen() === 'security'
        ? 'Account security'
        : ([...PERSONAL, ...ORGANIZATION].find((i) => i.id === this.screen())?.name ?? 'Settings'),
  );
  readonly sessions = signal<Session[]>([]);
  readonly name = signal('');
  readonly orgName = signal('');
  readonly workspace = signal('');
  readonly message = signal('');
  readonly error = signal('');

  constructor() {
    effect(() => {
      const screen = this.screen();
      untracked(() => this.load(screen));
    });
  }

  private load(screen: string) {
    this.message.set('');
    this.error.set('');
    if (screen === 'profile') {
      this.api.profile().subscribe({ next: (p) => this.name.set(p.full_name ?? ''), error: (e) => this.fail(e) });
    } else if (screen === 'sessions') {
      this.api.sessions().subscribe({ next: (s) => this.sessions.set(s), error: (e) => this.fail(e) });
    } else if (screen === 'organization') {
      this.api.organization().subscribe({
        next: (o) => {
          this.orgName.set(o.name);
          this.workspace.set(o.workspace ?? '');
        },
        error: (e) => this.fail(e),
      });
    }
  }

  private fail(e: HttpErrorResponse) {
    this.message.set('');
    this.error.set(typeof e.error?.detail === 'string' ? e.error.detail : 'That did not work. Try again.');
  }

  private saved(text: string) {
    this.error.set('');
    this.message.set(text);
    this.renamed.emit();
  }

  saveName(event: Event, name: string) {
    event.preventDefault();
    this.api.saveProfile(name).subscribe({ next: () => this.saved('Name saved.'), error: (e) => this.fail(e) });
  }

  saveOrg(event: Event, name: string, workspace: string) {
    event.preventDefault();
    this.api.saveOrganization(name, workspace).subscribe({ next: () => this.saved('Organization saved.'), error: (e) => this.fail(e) });
  }

  async end(session: Session) {
    if (!(await ask('Sign out that session?', 'Sign it out'))) return;
    this.api.endSession(session.id).subscribe({ next: () => this.load('sessions'), error: (e) => this.fail(e) });
  }
}
