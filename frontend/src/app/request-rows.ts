// Requests as a table: what, who asked, how risky, how long it has waited.
import { Component, input, output } from '@angular/core';
import { HitlRequest } from './api.service';
import { executionLabel, shownStatus } from './execution-state';
import { actionIcon, Icon } from './ui/icon';

export function askedBy(r: HitlRequest): string {
  return r.context_snapshot.agent ?? (r.context_snapshot.ai_reason ? 'Assistant' : (r.created_by ?? 'LangGate'));
}

export function ago(iso: string, now: number): string {
  const minutes = Math.max(0, Math.floor((now - Date.parse(iso)) / 60000));
  if (minutes < 60) return `${minutes} min`;
  return minutes < 2880 ? `${Math.floor(minutes / 60)} h` : `${Math.floor(minutes / 1440)} days`;
}

@Component({
  selector: 'app-rows',
  imports: [Icon],
  template: `
    @if (rows().length && compact()) {
      <div class="rows compact">
        @for (r of rows(); track r.id) {
          <button [class]="'item row ' + (done() ? 'done' : r.risk_level)" [class.on]="r.id === selected()" [attr.aria-current]="r.id === selected() ? 'true' : null" (click)="open.emit(r)">
            <app-icon [name]="icon(r.tool_name)" />
            <span class="what"><b>{{ r.summary }}</b><small>{{ by(r) }}</small></span>
            <span class="state">
              @if (done()) {
                <span class="status" [class]="'status ' + r.status">{{ shown(r).toLowerCase() }}</span>
              } @else {
                <span class="risk" [class]="'risk ' + r.risk_level">{{ r.risk_level.toLowerCase() }}</span>
                @if (note()) {
                  <small>{{ r.execution_status === 'DEAD_LETTER' ? 'Gave up: nothing was sent' : note() }}</small>
                } @else {
                  <small>{{ age(r.created_at, now()) }}</small>
                  @if (r.escalated_at) {
                    <small class="late">escalated</small>
                  }
                  @if (claimer()(r); as who) {
                    <small>claimed by {{ who }}</small>
                  }
                }
              }
            </span>
          </button>
        }
      </div>
    } @else if (rows().length) {
      <div class="rows">
        <div class="row head" aria-hidden="true">
          <span></span><span>Action</span><span>Asked by</span><span>Risk</span><span>{{ done() ? 'Outcome' : 'Waiting' }}</span><span></span>
        </div>
        @for (r of rows(); track r.id) {
          <button class="item row" [class]="'item row ' + (done() ? 'done' : r.risk_level)" (click)="open.emit(r)">
            <app-icon [name]="icon(r.tool_name)" />
            <b>{{ r.summary }}</b>
            <span class="by">{{ by(r) }}</span>
            <span class="risk" [class]="'risk ' + r.risk_level">
              <app-icon [name]="r.risk_level === 'LOW' ? 'low' : r.risk_level === 'MEDIUM' ? 'medium' : 'high'" />{{ r.risk_level }}
            </span>
            <span class="when">
              @if (done()) {
                <span class="status" [class]="'status ' + r.status">{{ shown(r) }}</span>
                @if (r.status === 'APPROVED' || r.status === 'EDITED') {
                  <small>{{ state(r.execution_status, r.outcome_source) }}</small>
                }
              } @else if (note()) {
                <small>{{ r.execution_status === 'DEAD_LETTER' ? 'Gave up: nothing was sent' : note() }}</small>
              } @else {
                <span>{{ age(r.created_at, now()) }}</span>
                <small>{{ left()(r) }}</small>
                @if (r.escalated_at) {
                  <small class="late">escalated</small>
                }
                @if (claimer()(r); as who) {
                  <small>claimed by {{ who }}</small>
                }
              }
            </span>
            <span class="go">{{ done() ? 'View' : 'Review' }}</span>
          </button>
        }
      </div>
    } @else if (empty()) {
      <p class="empty">{{ empty() }}</p>
    }
  `,
})
export class RequestRows {
  readonly rows = input.required<HitlRequest[]>();
  readonly now = input(Date.now());
  readonly done = input(false);
  readonly compact = input(false);
  readonly selected = input('');
  readonly note = input('');
  readonly empty = input('');
  readonly left = input<(r: HitlRequest) => string>(() => '');
  readonly claimer = input<(r: HitlRequest) => string | null>(() => null);
  readonly open = output<HitlRequest>();
  readonly by = askedBy;
  readonly age = ago;
  readonly icon = actionIcon;
  readonly state = executionLabel;
  readonly shown = shownStatus;
}
