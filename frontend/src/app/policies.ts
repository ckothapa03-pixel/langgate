// Limits for each tool, shown to admins only. The server enforces the same rule.
import { Component, inject, OnInit, signal } from '@angular/core';
import { ApiService, Policy, PolicyRule, PolicyVersion } from './api.service';

const RULES: { name: PolicyRule['rule']; label: string }[] = [
  { name: 'max', label: 'Never more than' },
  { name: 'max_increase_percent', label: 'Reviewer may raise it by at most (%)' },
  { name: 'finance_above', label: 'Needs a finance approver above' },
  { name: 'admin_above', label: 'Only an admin can approve above' },
];

@Component({
  selector: 'app-policies',
  template: `
    <section>
      <h2>Policies</h2>
      <p>Leave a box empty to switch that rule off.</p>
      @if (message()) {
        <p class="message">{{ message() }}</p>
      }
      @if (error()) {
        <p class="error">{{ error() }}</p>
      }

      @for (policy of policies(); track policy.tool_name) {
        <form (submit)="save($event, policy)">
          <h3>{{ policy.tool_name }}</h3>
          @for (field of policy.fields; track field) {
            @for (rule of rules; track rule.name) {
              <label>
                <span>{{ field }}: {{ rule.label }}</span>
                <input
                  type="number"
                  min="0"
                  step="any"
                  [name]="field + '|' + rule.name"
                  [value]="current(policy, field, rule.name)"
                />
              </label>
            }
          }
          <button type="submit">Save</button>
          <button type="button" (click)="showHistory(policy.tool_name)">History</button>
          @if (history()[policy.tool_name]; as versions) {
            <table>
              <tr>
                <th>Version</th>
                <th>Changed by</th>
                <th>When</th>
                <th>Rules</th>
              </tr>
              @for (v of versions; track v.version) {
                <tr>
                  <td>{{ v.version }}</td>
                  <td>{{ v.changed_by }}</td>
                  <td>{{ v.created_at.slice(0, 16).replace('T', ' ') }} UTC</td>
                  <td>{{ describe(v.rules) }}</td>
                </tr>
              }
            </table>
          }
        </form>
      }
    </section>
  `,
})
export class Policies implements OnInit {
  private api = inject(ApiService);
  readonly rules = RULES;
  readonly policies = signal<Policy[]>([]);
  readonly message = signal('');
  readonly error = signal('');
  readonly history = signal<Record<string, PolicyVersion[]>>({});

  showHistory(tool: string) {
    this.api.policyHistory(tool).subscribe({
      next: (versions) => this.history.update((all) => ({ ...all, [tool]: versions })),
      error: () => this.error.set('Could not load the history.'),
    });
  }

  describe(rules: PolicyRule[]) {
    return rules.map((r) => `${r.field} ${r.rule} ${r.value}`).join('; ') || 'no rules';
  }

  ngOnInit() {
    this.api.policies().subscribe({
      next: (list) => this.policies.set(list),
      error: () => this.error.set('Could not load the policies.'),
    });
  }

  current(policy: Policy, field: string, rule: string) {
    return policy.rules.find((r) => r.field === field && r.rule === rule)?.value ?? '';
  }

  save(event: Event, policy: Policy) {
    event.preventDefault();
    const data = new FormData(event.target as HTMLFormElement);
    const rules: PolicyRule[] = [];
    for (const [key, value] of data.entries()) {
      if (value === '') continue;
      const [field, rule] = key.split('|');
      rules.push({ field, rule: rule as PolicyRule['rule'], value: Number(value) });
    }
    this.message.set('');
    this.error.set('');
    this.api.savePolicy(policy.tool_name, rules).subscribe({
      next: () => {
        this.message.set(`Saved ${policy.tool_name}.`);
        if (this.history()[policy.tool_name]) this.showHistory(policy.tool_name);
      },
      error: () => this.error.set('Could not save. Use numbers of 0 or more.'),
    });
  }
}
