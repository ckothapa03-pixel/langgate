// Search, sort and filter controls above the queue.
import { AfterViewInit, Component, DestroyRef, ElementRef, inject, input, OnChanges, output } from '@angular/core';

@Component({
  selector: 'app-queue-filters',
  template: `
    <input #q data-key="q" class="search" type="search" aria-label="Search" placeholder="Search by order number or title" (input)="later('q', q.value)" />
    <details>
      <summary>Sort and filter</summary>
    <label>
      <span>Order</span>
      <select #sort data-key="sort" (change)="set('sort', sort.value)">
        <option value="newest">Newest first</option>
        <option value="oldest">Oldest first</option>
      </select>
    </label>
    <label>
      <span>Risk</span>
      <select #risk data-key="risk_level" (change)="set('risk_level', risk.value)">
        <option value="">All</option>
        <option value="HIGH,CRITICAL">High and critical</option>
        <option>CRITICAL</option>
        <option>HIGH</option>
        <option>MEDIUM</option>
        <option>LOW</option>
      </select>
    </label>
      <label>
        <span>Workflow</span>
        <select #wf data-key="workflow_name" (change)="set('workflow_name', wf.value)">
          <option value="">All</option>
          <option value="warranty_refund_v1">Refund</option>
          <option value="warranty_replacement_v1">Replacement</option>
          <option value="service_visit_v1">Service visit</option>
        </select>
      </label>
      <label>
        <span>Action</span>
        <select #tool data-key="tool_name" (change)="set('tool_name', tool.value)">
          <option value="">All</option>
          <option>issue_refund</option>
          <option>send_replacement</option>
          <option>schedule_visit</option>
        </select>
      </label>
      <label>
        <span>Needs role</span>
        <select #role data-key="assigned_role" (change)="set('assigned_role', role.value)">
          <option value="">Any</option>
          <option>APPROVER</option>
          <option>FINANCE_APPROVER</option>
          <option>ADMIN</option>
        </select>
      </label>
      <label>
        <span>Action result</span>
        <select #result data-key="execution_status" (change)="set('execution_status', result.value)">
          <option value="">Any</option>
          <option value="DONE">Executed</option>
          <option value="FAILED">Failed</option>
          <option value="SIMULATED">Simulated</option>
          <option value="WAITING_FOR_AGENT">Waiting for the agent</option>
          <option value="UNKNOWN">Not confirmed</option>
          <option value="DEAD_LETTER">Gave up</option>
        </select>
      </label>
      <label>
        <span>Time limit</span>
        <select #limit data-key="sla_status" (change)="set('sla_status', limit.value)">
          <option value="">Any</option>
          <option value="due_soon">Due soon</option>
          <option value="breached">Passed</option>
        </select>
      </label>
      <label>
        <span>Created from (UTC)</span>
        <input #from data-key="created_from" type="date" (change)="set('created_from', from.value)" />
      </label>
      <label>
        <span>Created to (UTC)</span>
        <input #to data-key="created_to" type="date" (change)="set('created_to', to.value)" />
      </label>
    </details>
  `,
})
export class QueueFilters implements AfterViewInit, OnChanges {
  readonly current = input<Record<string, string>>({});
  private host = inject<ElementRef<HTMLElement>>(ElementRef);
  readonly changed = output<Record<string, string>>();
  private values: Record<string, string> = {};
  private timer?: ReturnType<typeof setTimeout>;

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.timer));
  }

  ngOnChanges() {
    if (Object.keys(this.current()).length) return;
    this.values = {};
    for (const control of this.host.nativeElement.querySelectorAll<HTMLInputElement>('[data-key]')) {
      control.value = control.dataset['key'] === 'sort' ? 'newest' : '';
    }
  }

  // Coming back to the queue shows the filters that are still applied.
  ngAfterViewInit() {
    this.values = { ...this.current() };
    for (const control of this.host.nativeElement.querySelectorAll<HTMLInputElement>('[data-key]')) {
      const value = this.values[control.dataset['key']!];
      if (value) control.value = value;
    }
  }

  set(key: string, value: string) {
    this.values = { ...this.values, [key]: value };
    this.changed.emit(this.values);
  }

  // Waits for a pause in typing, so each letter does not send a request.
  later(key: string, value: string) {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.set(key, value.trim()), 300);
  }
}
