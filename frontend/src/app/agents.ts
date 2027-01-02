// Keys for other programs that send actions here for approval.
import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, effect, inject, output, signal, untracked } from '@angular/core';
import { shownStatus } from './execution-state';
import { Agent, ApiService, AuditEvent, EmergencyStop, HitlRequest } from './api.service';
import { Heading, Menu, MenuItem, Nav } from './nav';
import { ask } from './ui/confirm';

const ITEMS: MenuItem[] = [
  { id: 'emergency', name: 'Emergency controls', hint: 'Stop one agent, several, or everything', icon: 'high' },
  { id: 'all', name: 'All agents', hint: 'State, risk and key expiry', icon: 'layers' },
  { id: 'register', name: 'Register agent', hint: 'Make a key for a new program', icon: 'person' },
  { id: 'keys', name: 'API keys', hint: 'Replace, expire or revoke keys', icon: 'lock' },
  { id: 'tools', name: 'Tools & permissions', hint: 'Which actions each key may send', icon: 'edit' },
  { id: 'risk', name: 'Risk & restrictions', hint: 'The lowest risk each agent can claim', icon: 'shield' },
  { id: 'activity', name: 'Agent activity', hint: 'What an agent sent, and admin changes', icon: 'log' },
  { id: 'usage', name: 'Usage & limits', hint: 'Waiting and total actions', icon: 'chart' },
];
const WEEK = 7 * 86400 * 1000;

@Component({
  selector: 'app-agents',
  imports: [Menu, Heading, DatePipe],
  template: `
    @if (stopped().length) {
      <p class="halt" role="alert"><b>Stopped:</b> {{ stopped().join(', ') }}. They cannot send actions or collect approved values.</p>
    }
    @if (!screen()) {
      <app-heading title="Agents" />
      <app-menu base="agents" [items]="items" />
    } @else {
      <app-heading [title]="title()" back="agents" parent="Agents" />
      @if (message()) {
        <p class="message" role="status">{{ message() }}</p>
      }
      @if (error()) {
        <p class="error" role="alert">{{ error() }}</p>
      }
      @if (key(); as shown) {
        <p class="message" role="status">Copy this key now. It is not shown again.<br /><code class="key">{{ shown }}</code></p>
      }

      @switch (screen()) {
        @case ('register') {
          <form class="slab narrow" (submit)="$event.preventDefault(); add(name)">
            <p>A key can send actions and read the decisions on them. It can never approve.</p>
            <label><span>New agent name</span><input #name type="text" name="agent" placeholder="billing-bot" autocomplete="off" /></label>
            <button type="submit">Create key</button>
          </form>
        }
        @case ('activity') {
          <div class="toolbar">
            <select #who aria-label="Agent" (change)="pick(who.value)">
              @for (a of agents(); track a.name) {
                <option [value]="a.name" [selected]="a.name === chosen()">{{ a.name }}</option>
              }
            </select>
          </div>
          <h2>Actions it sent</h2>
          <div class="grid-scroll">
            <table>
              <thead><tr><th>Sent</th><th>Action</th><th>Risk</th><th>Status</th></tr></thead>
              <tbody>
                @for (r of sent(); track r.id) {
                  <tr><td>{{ r.created_at | date: 'd MMM, HH:mm' }}</td><td><a [href]="'#/queue/' + r.id">{{ r.summary }}</a></td><td>{{ r.risk_level }}</td><td>{{ statusText(r) }}</td></tr>
                } @empty {
                  <tr><td colspan="4">This agent has not sent anything.</td></tr>
                }
              </tbody>
            </table>
          </div>
          <h2>Changes to agents</h2>
          <div class="grid-scroll">
            <table>
              <thead><tr><th>Time</th><th>Event</th><th>By</th><th>Agent</th><th>Reason</th></tr></thead>
              <tbody>
                @for (e of events(); track e.seq_id) {
                  <tr><td>{{ e.created_at | date: 'd MMM, HH:mm' }}</td><td>{{ e.event_type }}</td><td>{{ e.actor_id }}</td><td>{{ e.request_id }}</td><td class="wrap">{{ e.reason }}</td></tr>
                } @empty {
                  <tr><td colspan="5">Nothing yet.</td></tr>
                }
              </tbody>
            </table>
          </div>
        }
        @case ('emergency') {
          <section class="slab stop-panel">
            <h2>Stop everything in this organization</h2>
            @if (stop(); as s) {
              <p class="why">
                {{ s.enabled
                  ? 'It is on. Nothing can be approved or run, and agents get no approved values.'
                  : 'Blocks every approval and every action at once. A call already sent cannot be recalled, and time limits keep running.' }}
              </p>
              <form class="toolbar" (submit)="$event.preventDefault(); toggle(!s.enabled, why)">
                <input #why type="text" name="reason" maxlength="500" aria-label="Reason" placeholder="Reason" autocomplete="off" />
                <button [class.reject]="!s.enabled" [class.primary]="s.enabled" type="submit">
                  {{ s.enabled ? 'Turn off the stop' : 'Stop all actions' }}
                </button>
              </form>
            }
          </section>
          <section class="slab">
            <h2>Stop chosen agents</h2>
            <p>A stopped agent cannot send actions or collect approved values. Other agents and organizations are not affected. Actions already dispatched cannot be recalled.</p>
            @for (a of agents(); track a.name) {
              <label class="pick"><input type="checkbox" [checked]="picked().has(a.name)" (change)="choose(a.name)" /><span>{{ a.name }}{{ a.stopped ? ' (stopped)' : '' }}</span></label>
            } @empty {
              <p>No agents yet.</p>
            }
            <div class="toolbar">
              <input #reason type="text" name="agent-reason" maxlength="500" aria-label="Reason for chosen agents" placeholder="Reason" autocomplete="off" />
              <button class="reject" [disabled]="!picked().size" (click)="setStopped(true, reason)">Stop selected</button>
              <button [disabled]="!picked().size" (click)="setStopped(false, reason)">Resume selected</button>
            </div>
          </section>
        }
        @default {
          @if (agents().length) {
            <div class="grid-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Agent</th><th>State</th>
                    @switch (screen()) {
                      @case ('all') { <th>Lowest risk</th><th>Key</th><th>Created by</th><th></th> }
                      @case ('keys') { <th>Expiry</th><th>Days valid</th><th></th> }
                      @case ('tools') { <th>Allowed tools (empty: every tool)</th> }
                      @case ('risk') { <th>Lowest risk</th> }
                      @case ('usage') { <th>Waiting (limit 100)</th><th>Sent in total</th> }
                    }
                  </tr>
                </thead>
                <tbody>
                  @for (agent of agents(); track agent.name) {
                    <tr>
                      <td>{{ agent.name }}</td>
                      <td>{{ state(agent) }}</td>
                      @switch (screen()) {
                        @case ('all') {
                          <td>{{ agent.min_risk }}</td>
                          <td [class.warn]="expiring(agent)">{{ expiry(agent) }}</td>
                          <td>{{ agent.created_by }}</td>
                          <td>
                            @if (agent.active) {
                              <button class="reject" (click)="disable(agent)">Disable</button>
                            } @else {
                              <button (click)="enable(agent)">Enable</button>
                            }
                          </td>
                        }
                        @case ('keys') {
                          <td [class.warn]="expiring(agent)">{{ expiry(agent) }}</td>
                          <td>
                            <form class="toolbar" (submit)="$event.preventDefault(); setExpiry(agent, days.value)">
                              <input #days type="number" min="1" max="365" placeholder="No expiry" [attr.aria-label]="'Days the key stays valid for ' + agent.name" />
                              <button type="submit">Save expiry</button>
                            </form>
                          </td>
                          <td>
                            <button (click)="replace(agent)">Replace key</button>
                            @if (agent.active) {
                              <button class="reject" (click)="disable(agent)">Revoke</button>
                            }
                          </td>
                        }
                        @case ('tools') {
                          <td>
                            <form class="toolbar" (submit)="$event.preventDefault(); setTools(agent, tools.value)">
                              <input #tools type="text" [value]="agent.tools.join(', ')" placeholder="Every tool" [attr.aria-label]="'Allowed tools for ' + agent.name" autocomplete="off" />
                              <button type="submit">Save tools</button>
                            </form>
                          </td>
                        }
                        @case ('risk') {
                          <td>
                            <select #floor [attr.aria-label]="'Lowest risk for ' + agent.name" (change)="setRisk(agent, floor.value)">
                              @for (level of levels; track level) {
                                <option [value]="level" [selected]="level === agent.min_risk">{{ level }}</option>
                              }
                            </select>
                          </td>
                        }
                        @case ('usage') {
                          <td>{{ usage()[agent.name]?.waiting ?? '–' }}</td>
                          <td>{{ usage()[agent.name]?.total ?? '–' }}</td>
                        }
                      }
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          } @else {
            <p class="empty">No agents yet. <button class="link" (click)="nav.go('agents', 'register')">Register one</button></p>
          }
        }
      }
    }
  `,
})
export class Agents {
  readonly statusText = shownStatus;
  private api = inject(ApiService);
  readonly nav = inject(Nav);
  readonly items = ITEMS;
  readonly levels = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'];
  readonly screen = computed(() => this.nav.path()[1] ?? '');
  readonly title = computed(() => ITEMS.find((i) => i.id === this.screen())?.name ?? 'Agents');
  readonly agents = signal<Agent[]>([]);
  readonly stopped = computed(() => this.agents().filter((a) => a.stopped).map((a) => a.name));
  readonly picked = signal(new Set<string>());
  readonly chosen = signal('');
  readonly sent = signal<HitlRequest[]>([]);
  readonly events = signal<(AuditEvent & { request_id?: string })[]>([]);
  readonly usage = signal<Record<string, { waiting: number; total: number }>>({});
  readonly stop = signal<EmergencyStop | null>(null);
  readonly key = signal('');
  readonly error = signal('');
  readonly message = signal('');
  readonly stopChanged = output<void>();

  constructor() {
    effect(() => {
      const screen = this.screen();
      untracked(() => {
        this.key.set('');
        this.error.set('');
        this.message.set('');
        this.picked.set(new Set());
        this.load(screen);
      });
    });
  }

  private load(screen = this.screen()) {
    this.api.agents().subscribe({
      next: (agents) => {
        this.agents.set(agents);
        if (screen === 'activity') this.pick(this.chosen() || agents[0]?.name || '');
        if (screen === 'usage') agents.forEach((a) => this.count(a.name));
      },
      error: (e) => this.fail(e),
    });
    if (screen === 'emergency') {
      this.api.emergencyStop().subscribe({ next: (s) => this.stop.set(s), error: (e) => this.fail(e) });
    }
    if (screen === 'activity') {
      this.api.auditLogs({ thread_id: 'agents', order: 'desc', limit: 50 }).subscribe({ next: (r) => this.events.set(r.body ?? []), error: (e) => this.fail(e) });
    }
  }

  private count(name: string) {
    const by = { created_by: `agent:${name}` };
    const put = (key: 'waiting' | 'total', value: string | null) =>
      this.usage.update((all) => ({ ...all, [name]: { ...(all[name] ?? { waiting: 0, total: 0 }), [key]: Number(value ?? 0) } }));
    this.api.list('open', 1, by).subscribe({ next: (r) => put('waiting', r.headers.get('X-Total-Count')), error: (e) => this.fail(e) });
    this.api.list('decided', 1, by).subscribe({
      next: (d) =>
        this.api.list('open', 1, by).subscribe((o) => put('total', String(Number(d.headers.get('X-Total-Count') ?? 0) + Number(o.headers.get('X-Total-Count') ?? 0)))),
      error: (e) => this.fail(e),
    });
  }

  pick(name: string) {
    this.chosen.set(name);
    if (!name) return;
    this.api.list('open', 50, { created_by: `agent:${name}` }).subscribe((open) =>
      this.api.list('decided', 50, { created_by: `agent:${name}` }).subscribe((done) =>
        this.sent.set([...(open.body ?? []), ...(done.body ?? [])]),
      ),
    );
  }

  choose(name: string) {
    const next = new Set(this.picked());
    if (!next.delete(name)) next.add(name);
    this.picked.set(next);
  }

  async toggle(enabled: boolean, reason: HTMLInputElement) {
    if (!reason.value.trim()) return this.error.set('Please enter a reason.');
    if (enabled && !(await ask('Stop all agent actions now?', 'Stop everything'))) return;
    this.error.set('');
    this.api.setEmergencyStop(enabled, reason.value.trim()).subscribe({
      next: (s) => {
        reason.value = '';
        this.stop.set(s);
        this.stopChanged.emit();
      },
      error: (e) => this.fail(e),
    });
  }

  async setStopped(stop: boolean, reason: HTMLInputElement) {
    const names = [...this.picked()];
    if (!reason.value.trim()) return this.error.set('Please enter a reason.');
    if (!(await ask(`${stop ? 'Stop' : 'Resume'} ${names.join(', ')}?`, stop ? 'Stop' : 'Resume'))) return;
    this.error.set('');
    this.api.stopAgents(names, stop, reason.value.trim()).subscribe({
      next: () => {
        reason.value = '';
        this.message.set(`${stop ? 'Stopped' : 'Resumed'}: ${names.join(', ')}.`);
        this.picked.set(new Set());
        this.load();
        this.stopChanged.emit();
      },
      error: (e) => this.fail(e),
    });
  }

  private fail(e: HttpErrorResponse) {
    this.key.set('');
    this.error.set(
      typeof e.error?.detail === 'string'
        ? e.error.detail
        : e.status === 422
          ? 'Check the value: names use 3 to 31 lower-case letters, digits, - or _; days are 1 to 365.'
          : 'Could not reach the server.',
    );
  }

  private done(text = '') {
    this.error.set('');
    this.message.set(text);
    this.load();
  }

  add(input: HTMLInputElement) {
    this.api.createAgent(input.value.trim()).subscribe({
      next: ({ key }) => {
        input.value = '';
        this.done();
        this.key.set(key);
      },
      error: (e) => this.fail(e),
    });
  }

  async replace(agent: Agent) {
    if (!(await ask(`Replace the key for ${agent.name}? The old key stops working.`, 'Replace key'))) return;
    this.api.newAgentKey(agent.name).subscribe({
      next: ({ key }) => {
        this.done();
        this.key.set(key);
      },
      error: (e) => this.fail(e),
    });
  }

  setRisk(agent: Agent, level: string) {
    this.api.setAgentRisk(agent.name, level).subscribe({ next: () => this.done('Saved.'), error: (e) => this.fail(e) });
  }

  state(agent: Agent) {
    return agent.stopped ? 'Stopped' : agent.active ? 'Active' : 'Disabled';
  }

  expiring(agent: Agent) {
    return !!agent.expires_at && agent.expires_at * 1000 - Date.now() < WEEK;
  }

  expiry(agent: Agent): string {
    if (!agent.expires_at) return 'Does not expire';
    const when = new Date(agent.expires_at * 1000);
    return (when.getTime() > Date.now() ? 'Expires ' : 'Expired ') + when.toLocaleDateString();
  }

  setTools(agent: Agent, tools: string) {
    const names = tools.split(',').map((t) => t.trim()).filter(Boolean);
    this.api.setAgentLimits(agent.name, { tools: names }).subscribe({ next: () => this.done('Tools saved.'), error: (e) => this.fail(e) });
  }

  async setExpiry(agent: Agent, days: string) {
    if (!days && agent.expires_at && !(await ask(`Remove the expiry for ${agent.name}?`, 'Remove expiry'))) return;
    this.api
      .setAgentLimits(agent.name, { expires_in_days: days ? Number(days) : null })
      .subscribe({ next: () => this.done('Expiry saved.'), error: (e) => this.fail(e) });
  }

  disable(agent: Agent) {
    ask(`Disable ${agent.name}? Its key stops working.`, 'Disable').then((yes) => {
      if (yes) this.api.disableAgent(agent.name).subscribe({ next: () => this.done(), error: (e) => this.fail(e) });
    });
  }

  enable(agent: Agent) {
    this.api.enableAgent(agent.name).subscribe({ next: () => this.done(), error: (e) => this.fail(e) });
  }
}
