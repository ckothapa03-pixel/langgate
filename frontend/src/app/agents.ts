// Keys for other programs that send actions here for approval.
import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, OnInit, output, signal } from '@angular/core';
import { Agent, ApiService, EmergencyStop } from './api.service';
import { ask } from './ui/confirm';

@Component({
  selector: 'app-agents',
  template: `
    <section class="panel stop-panel">
      <h2>Emergency stop</h2>
      @if (stop(); as s) {
        <p class="why">
          {{ s.enabled
            ? 'It is on. Nothing can be approved or run, and agents get no approved values.'
            : 'Turn this on if something is wrong. It blocks every approval and every action at once. A call already sent cannot be recalled, and time limits keep running.' }}
        </p>
        <form class="toolbar" (submit)="$event.preventDefault(); toggle(!s.enabled, why)">
          <label>
            <span>Reason</span>
            <input #why type="text" name="reason" maxlength="500" autocomplete="off" />
          </label>
          <button [class.reject]="!s.enabled" [class.primary]="s.enabled" type="submit">
            {{ s.enabled ? 'Turn off the stop' : 'Stop all actions' }}
          </button>
        </form>
      }
      @if (stopError()) {
        <p class="error" role="alert">{{ stopError() }}</p>
      }
    </section>

    <section class="panel">
      <h2>Agents</h2>
      <p class="why">
        Each agent gets its own key. A key can send actions and read the decisions on them. It can
        never approve. It can rate an action above its lowest risk, but not below it.
      </p>

      <form class="toolbar" (submit)="$event.preventDefault(); add(name)">
        <label>
          <span>New agent name</span>
          <input #name type="text" name="agent" placeholder="billing-bot" autocomplete="off" />
        </label>
        <button class="primary" type="submit">Create key</button>
      </form>

      @if (error()) {
        <p class="error" role="alert">{{ error() }}</p>
      }
      @if (key(); as shown) {
        <p class="message" role="status">
          Copy this key now. It is not shown again.<br />
          <code class="key">{{ shown }}</code>
        </p>
      }

      @if (agents().length) {
        <div class="scroll">
          <table>
            <tr>
              <th>Agent</th>
              <th>State</th>
              <th>Lowest risk</th>
              <th>Limits</th>
              <th>Created by</th>
              <th>Actions</th>
            </tr>
            @for (agent of agents(); track agent.name) {
              <tr>
                <td>{{ agent.name }}</td>
                <td>{{ agent.active ? 'Active' : 'Disabled' }}</td>
                <td>
                  <select #floor [attr.aria-label]="'Lowest risk for ' + agent.name" (change)="setRisk(agent, floor.value)">
                    @for (level of levels; track level) {
                      <option [value]="level" [selected]="level === agent.min_risk">{{ level }}</option>
                    }
                  </select>
                </td>
                <td>
                  <form class="limits" (submit)="$event.preventDefault(); setLimits(agent, tools.value, days.value)">
                    <input #tools type="text" [value]="agent.tools.join(', ')" placeholder="Every tool"
                      [attr.aria-label]="'Allowed tools for ' + agent.name" autocomplete="off" />
                    <input #days type="number" min="1" max="365" placeholder="Days valid"
                      [attr.aria-label]="'Days the key stays valid for ' + agent.name" />
                    <button type="submit">Save limits</button>
                  </form>
                  <small>{{ expiry(agent) }}</small>
                </td>
                <td>{{ agent.created_by }}</td>
                <td>
                  <button (click)="replace(agent)">Replace key</button>
                  @if (agent.active) {
                    <button class="reject" (click)="disable(agent)">Disable</button>
                  }
                </td>
              </tr>
            }
          </table>
        </div>
      } @else {
        <p class="empty">No agents yet.</p>
      }
    </section>
  `,
})
export class Agents implements OnInit {
  private api = inject(ApiService);
  readonly agents = signal<Agent[]>([]);
  readonly key = signal('');
  readonly error = signal('');
  readonly stop = signal<EmergencyStop | null>(null);
  readonly stopError = signal('');
  readonly stopChanged = output<void>();

  ngOnInit() {
    this.load();
    this.api.emergencyStop().subscribe({
      next: (s) => this.stop.set(s),
      error: () => this.stopError.set('Could not reach the server.'),
    });
  }

  async toggle(enabled: boolean, reason: HTMLInputElement) {
    if (!reason.value.trim()) {
      this.stopError.set('Please enter a reason.');
      return;
    }
    if (enabled && !(await ask('Stop all agent actions now?', 'Stop everything'))) return;
    this.stopError.set('');
    this.api.setEmergencyStop(enabled, reason.value.trim()).subscribe({
      next: (s) => {
        reason.value = '';
        this.stop.set(s);
        this.stopChanged.emit();
      },
      error: (e) => this.stopError.set(e.error?.detail ?? 'Could not reach the server.'),
    });
  }

  private load() {
    this.api.agents().subscribe({ next: (a) => this.agents.set(a), error: (e) => this.fail(e) });
  }

  private show(key: string) {
    this.error.set('');
    this.key.set(key);
    this.load();
  }

  private fail(e: HttpErrorResponse) {
    this.key.set('');
    this.error.set(
      e.status === 422
        ? 'Use 3 to 31 lower-case letters, digits, - or _, starting with a letter.'
        : (e.error?.detail ?? 'Could not reach the server.'),
    );
  }

  add(input: HTMLInputElement) {
    this.api.createAgent(input.value.trim()).subscribe({
      next: ({ key }) => {
        input.value = '';
        this.show(key);
      },
      error: (e) => this.fail(e),
    });
  }

  async replace(agent: Agent) {
    if (!(await ask(`Replace the key for ${agent.name}? The old key stops working.`, 'Replace key'))) return;
    this.api.newAgentKey(agent.name).subscribe({ next: ({ key }) => this.show(key), error: (e) => this.fail(e) });
  }

  readonly levels = ['LOW', 'MEDIUM', 'HIGH', 'CRITICAL'];

  setRisk(agent: Agent, level: string) {
    this.error.set('');
    this.api.setAgentRisk(agent.name, level).subscribe({
      next: () => this.load(),
      error: (e) => {
        this.fail(e);
        this.load();
      },
    });
  }

  expiry(agent: Agent): string {
    if (!agent.expires_at) return 'Key does not expire';
    const when = new Date(agent.expires_at * 1000);
    return (when.getTime() > Date.now() ? 'Key expires ' : 'Key expired ') + when.toLocaleDateString();
  }

  async setLimits(agent: Agent, tools: string, days: string) {
    // Saving replaces both limits, so say so before an expiry is removed by an empty box.
    if (!days && agent.expires_at && !(await ask(`Remove the expiry for ${agent.name}?`, 'Remove expiry'))) return;
    const names = tools.split(',').map((t) => t.trim()).filter(Boolean);
    this.error.set('');
    this.api.setAgentLimits(agent.name, names, days ? Number(days) : null).subscribe({
      next: () => this.load(),
      error: (e) => this.error.set(typeof e.error?.detail === 'string' ? e.error.detail
        : 'Use tool names separated by commas, and 1 to 365 days.'),
    });
  }

  async disable(agent: Agent) {
    if (!(await ask(`Disable ${agent.name}?`, 'Disable'))) return;
    this.api.disableAgent(agent.name).subscribe({ next: () => this.show(''), error: (e) => this.fail(e) });
  }
}
