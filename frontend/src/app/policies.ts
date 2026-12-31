// Limits for each action, shown to admins only. The server enforces every rule.
import { DatePipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { ApiService, Policy, PolicyRule, PolicyVersion, Simulation } from './api.service';
import { Heading, Menu, MenuItem, Nav } from './nav';
import { ask } from './ui/confirm';

const ITEMS: MenuItem[] = [
  { id: 'all', name: 'All policies', hint: 'What is limited, and where', icon: 'shield' },
  { id: 'limits', name: 'Financial limits', hint: 'Maximums and who must approve', icon: 'edit' },
  { id: 'simulator', name: 'Simulator', hint: 'Test a value without doing anything', icon: 'check' },
  { id: 'history', name: 'Version history', hint: 'Compare and restore earlier rules', icon: 'log' },
  { id: 'export', name: 'Export', hint: 'Download the rules in force', icon: 'arrow' },
  { id: 'agents', name: 'Agent restrictions', hint: 'Lowest risk and allowed tools', icon: 'layers', to: ['agents', 'risk'] },
];
const RULES: { name: PolicyRule['rule']; label: string }[] = [
  { name: 'max', label: 'Never more than' },
  { name: 'max_increase_percent', label: 'Reviewer may raise it by at most (%)' },
  { name: 'finance_above', label: 'Needs a finance approver above' },
  { name: 'admin_above', label: 'Only an admin can approve above' },
];
const NAMES: Record<string, string> = { issue_refund: 'Refunds', send_replacement: 'Replacements' };
const UNITS: Record<string, string> = { refund_amount: 'Refund amount (order currency)', quantity: 'Quantity (items)' };

@Component({
  selector: 'app-policies',
  imports: [Menu, Heading, DatePipe],
  template: `
    @if (!screen()) {
      <app-heading title="Policies" />
      <app-menu base="policies" [items]="items" />
    } @else {
      <app-heading [title]="title()" back="policies" parent="Policies" />
      @if (message()) {
        <p class="message" role="status">{{ message() }}</p>
      }
      @if (error()) {
        <p class="error" role="alert">{{ error() }}</p>
      }

      @if (screen() === 'limits' || screen() === 'simulator' || screen() === 'history') {
        <div class="tabs" aria-label="Action">
          @for (p of policies(); track p.tool_name) {
            <button [class.on]="p.tool_name === tool()" [attr.aria-pressed]="p.tool_name === tool()" (click)="pick(p.tool_name)">{{ name(p.tool_name) }}</button>
          }
        </div>
      }

      @switch (screen()) {
        @case ('all') {
          <div class="grid-scroll">
            <table>
              <thead><tr><th>Policy</th><th>Status</th><th>Applies to</th><th>Rules in force</th></tr></thead>
              <tbody>
                @for (p of policies(); track p.tool_name) {
                  <tr>
                    <td><b>{{ name(p.tool_name) }}</b><br /><small>{{ p.tool_name }}</small></td>
                    <td>{{ on(p.rules).length ? 'On' : 'Off' }}</td>
                    <td>Whole organization</td>
                    <td class="wrap">{{ describe(p.rules) }}</td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        }
        @case ('limits') {
          @for (policy of current(); track policy.tool_name) {
            <form class="slab" (submit)="save($event, policy)" #form>
              <p>Tick a rule to switch it on. Rules this screen cannot show are kept as they are.</p>
              @for (field of policy.fields; track field) {
                <h2>{{ unit(field) }}</h2>
                @for (rule of rules; track rule.name) {
                  <div class="rule">
                    <input type="checkbox" [name]="field + '|' + rule.name + '|on'" [checked]="isOn(policy, field, rule.name)" [attr.aria-label]="rule.label + ': on'" />
                    <label>
                      <span>{{ rule.label }}</span>
                      <input type="number" min="0" step="any" [name]="field + '|' + rule.name" [value]="stored(policy, field, rule.name)" (input)="tick($event)" />
                    </label>
                  </div>
                }
              }
              <button type="submit">Save rules</button>
              <h2>Test this draft</h2>
              <div class="toolbar">
                <input #value type="number" min="0" step="any" aria-label="Value to test" placeholder="Value to test" />
                <button type="button" (click)="test(policy, value.value, '', draft(form))">Test draft</button>
              </div>
            </form>
          }
        }
        @case ('simulator') {
          @for (policy of current(); track policy.tool_name) {
            <form class="slab narrow" (submit)="$event.preventDefault(); test(policy, value.value, proposed.value)">
              <p>Uses the rules in force. Nothing is created, approved or run.</p>
              <label><span>Value to approve</span><input #value type="number" min="0" step="any" /></label>
              <label><span>Agent proposed (optional)</span><input #proposed type="number" min="0" step="any" /></label>
              <button type="submit">Test</button>
            </form>
          }
        }
        @case ('history') {
          <div class="grid-scroll">
            <table>
              <thead><tr><th>Version</th><th>Changed by</th><th>When</th><th>Compared with now</th><th></th></tr></thead>
              <tbody>
                @for (v of history(); track v.version; let first = $first) {
                  <tr>
                    <td>{{ v.version }}</td>
                    <td>{{ v.changed_by }}</td>
                    <td>{{ v.created_at | date: 'd MMM, HH:mm' }}</td>
                    <td class="wrap">
                      @if (first) {
                        In force: {{ describe(v.rules) }}
                      } @else {
                        {{ describe(v.rules) }}
                        @for (line of difference(v.rules); track line) {
                          <br /><small>{{ line }}</small>
                        }
                      }
                    </td>
                    <td>
                      @if (!first) {
                        <button (click)="restore(v)">Restore</button>
                      }
                    </td>
                  </tr>
                }
              </tbody>
            </table>
          </div>
        }
        @case ('export') {
          <div class="slab narrow">
            <p>A JSON file with the rules in force for each action.</p>
            <button class="primary" (click)="export()">Download rules</button>
          </div>
        }
      }
      @if (outcome(); as o) {
        <p [class]="o.outcome === 'ALLOWED' ? 'message' : 'alert'" role="status">
          @if (o.outcome === 'ALLOWED') {
            Allowed. It can be approved by: {{ o.approver }}.
          } @else {
            Blocked. Nobody can approve this value.
          }
          Matching rules: {{ describe(o.matched) }}.
        </p>
      }
    }
  `,
})
export class Policies {
  private api = inject(ApiService);
  private nav = inject(Nav);
  readonly items = ITEMS;
  readonly rules = RULES;
  readonly screen = computed(() => this.nav.path()[1] ?? '');
  readonly title = computed(() => ITEMS.find((i) => i.id === this.screen())?.name ?? 'Policies');
  readonly policies = signal<Policy[]>([]);
  readonly tool = signal('issue_refund');
  readonly current = computed(() => this.policies().filter((p) => p.tool_name === this.tool()));
  readonly history = signal<PolicyVersion[]>([]);
  readonly outcome = signal<Simulation | null>(null);
  readonly message = signal('');
  readonly error = signal('');

  constructor() {
    effect(() => {
      this.screen();
      untracked(() => {
        this.clear();
        this.load();
      });
    });
  }

  private clear() {
    this.message.set('');
    this.error.set('');
    this.outcome.set(null);
  }

  private load() {
    this.api.policies().subscribe({ next: (list) => this.policies.set(list), error: (e) => this.failed(e) });
    if (this.screen() === 'history') {
      this.api.policyHistory(this.tool()).subscribe({ next: (v) => this.history.set(v), error: (e) => this.failed(e) });
    }
  }

  private failed(e: HttpErrorResponse) {
    this.error.set(typeof e.error?.detail === 'string' ? e.error.detail : 'Could not save or load. Use numbers of 0 or more.');
  }

  pick(tool: string) {
    this.tool.set(tool);
    this.clear();
    this.history.set([]);
    this.load();
  }

  name = (tool: string) => NAMES[tool] ?? tool;
  unit = (field: string) => UNITS[field] ?? field;
  on = (rules: PolicyRule[]) => rules.filter((r) => r.enabled !== false);

  describe(rules: PolicyRule[]) {
    return (
      this.on(rules)
        .map((r) => `${RULES.find((x) => x.name === r.rule)?.label ?? r.rule.replace(/_/g, ' ')} ${r.value}`)
        .join('; ') || 'none'
    );
  }

  difference(old: PolicyRule[]) {
    const now = this.history()[0]?.rules ?? [];
    const lines = (rules: PolicyRule[]) => this.on(rules).map((r) => this.describe([r]));
    const [a, b] = [lines(old), lines(now)];
    return [
      ...a.filter((l) => !b.includes(l)).map((l) => `Restoring adds: ${l}`),
      ...b.filter((l) => !a.includes(l)).map((l) => `Restoring removes: ${l}`),
    ];
  }

  private find(policy: Policy, field: string, rule: string) {
    return policy.rules.find((r) => r.field === field && r.rule === rule);
  }

  stored = (policy: Policy, field: string, rule: string) => this.find(policy, field, rule)?.value ?? '';
  isOn = (policy: Policy, field: string, rule: string) => !!this.find(policy, field, rule) && this.find(policy, field, rule)?.enabled !== false;

  // Typing a number switches its rule on; emptying it switches it off.
  tick(event: Event) {
    const input = event.target as HTMLInputElement;
    const box = input.form?.elements.namedItem(input.name + '|on') as HTMLInputElement | null;
    if (box) box.checked = input.value !== '';
  }

  draft(form: HTMLFormElement): PolicyRule[] {
    const data = new FormData(form);
    const rules: PolicyRule[] = [];
    for (const [key, value] of data.entries()) {
      const [field, rule, flag] = key.split('|');
      if (flag || value === '') continue;
      const entry: PolicyRule = { field, rule: rule as PolicyRule['rule'], value: Number(value) };
      if (!data.has(key + '|on')) entry.enabled = false;
      rules.push(entry);
    }
    return rules;
  }

  save(event: Event, policy: Policy) {
    event.preventDefault();
    const rules = this.draft(event.target as HTMLFormElement);
    this.clear();
    this.api.savePolicy(policy.tool_name, rules).subscribe({
      next: () => {
        this.message.set(`Saved ${this.name(policy.tool_name).toLowerCase()} rules.`);
        this.load();
      },
      error: (e) => this.failed(e),
    });
  }

  test(policy: Policy, value: string, proposed: string, rules?: PolicyRule[]) {
    this.clear();
    if (value === '') return this.error.set('Enter a value to test.');
    this.api
      .simulate(policy.tool_name, { value: Number(value), ...(proposed ? { proposed: Number(proposed) } : {}), ...(rules ? { rules } : {}) })
      .subscribe({ next: (o) => this.outcome.set(o), error: (e) => this.failed(e) });
  }

  async restore(version: PolicyVersion) {
    if (!(await ask(`Put version ${version.version} back in force?`, 'Restore'))) return;
    this.clear();
    this.api.restorePolicy(this.tool(), version.version).subscribe({
      next: () => {
        this.message.set(`Restored version ${version.version}. It is recorded as a new version.`);
        this.load();
      },
      error: (e) => this.failed(e),
    });
  }

  export() {
    const rules = Object.fromEntries(this.policies().map((p) => [p.tool_name, p.rules]));
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([JSON.stringify(rules, null, 2)], { type: 'application/json' }));
    link.download = 'policies.json';
    link.click();
    URL.revokeObjectURL(link.href);
  }
}
