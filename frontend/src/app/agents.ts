// Keys for other programs that send actions here for approval.
import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, OnInit, signal } from '@angular/core';
import { Agent, ApiService } from './api.service';

@Component({
  selector: 'app-agents',
  template: `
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

  ngOnInit() {
    this.load();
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

  replace(agent: Agent) {
    if (!confirm(`Replace the key for ${agent.name}? The old key stops working.`)) return;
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

  disable(agent: Agent) {
    if (!confirm(`Disable ${agent.name}?`)) return;
    this.api.disableAgent(agent.name).subscribe({ next: () => this.show(''), error: (e) => this.fail(e) });
  }
}
