// Search, sort and filter controls above the queue.
import { Component, DestroyRef, inject, output } from '@angular/core';

@Component({
  selector: 'app-queue-filters',
  template: `
    <label>
      <span>Search</span>
      <input #q type="search" placeholder="Order number or words" (input)="later('q', q.value)" />
    </label>
    <label>
      <span>Order</span>
      <select #sort (change)="set('sort', sort.value)">
        <option value="newest">Newest first</option>
        <option value="oldest">Oldest first</option>
      </select>
    </label>
    <label>
      <span>Risk</span>
      <select #risk (change)="set('risk_level', risk.value)">
        <option value="">All</option>
        <option>CRITICAL</option>
        <option>HIGH</option>
        <option>MEDIUM</option>
        <option>LOW</option>
      </select>
    </label>
    <details>
      <summary>More filters</summary>
      <label>
        <span>Workflow</span>
        <select #wf (change)="set('workflow_name', wf.value)">
          <option value="">All</option>
          <option value="warranty_refund_v1">Refund</option>
          <option value="warranty_replacement_v1">Replacement</option>
          <option value="service_visit_v1">Service visit</option>
        </select>
      </label>
      <label>
        <span>Action</span>
        <select #tool (change)="set('tool_name', tool.value)">
          <option value="">All</option>
          <option>issue_refund</option>
          <option>send_replacement</option>
          <option>schedule_visit</option>
        </select>
      </label>
      <label>
        <span>Needs role</span>
        <select #role (change)="set('assigned_role', role.value)">
          <option value="">Any</option>
          <option>APPROVER</option>
          <option>FINANCE_APPROVER</option>
          <option>ADMIN</option>
        </select>
      </label>
      <label>
        <span>Time limit</span>
        <select #limit (change)="set('sla_status', limit.value)">
          <option value="">Any</option>
          <option value="due_soon">Due within 15 minutes</option>
          <option value="breached">Passed</option>
        </select>
      </label>
      <label>
        <span>Created from (UTC)</span>
        <input #from type="date" (change)="set('created_from', from.value)" />
      </label>
      <label>
        <span>Created to (UTC)</span>
        <input #to type="date" (change)="set('created_to', to.value)" />
      </label>
    </details>
  `,
})
export class QueueFilters {
  readonly changed = output<Record<string, string>>();
  private values: Record<string, string> = {};
  private timer?: ReturnType<typeof setTimeout>;

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.timer));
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
