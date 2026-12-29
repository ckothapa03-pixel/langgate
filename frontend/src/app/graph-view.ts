// Draws the workflow as a track with a barrier at the approval step. Enough for a straight-line graph;
// use a graph library (e.g. Cytoscape) once workflows branch.
import { Component, effect, inject, input, signal } from '@angular/core';
import { ApiService, GraphNode } from './api.service';

@Component({
  selector: 'app-graph',
  template: `
    <ol class="track">
      @for (node of nodes(); track node.id) {
        <li [class]="node.state" [class.gate]="isGate(node.id)">
          @if (isGate(node.id)) {
            <span class="boom" [class.open]="node.state === 'done'" aria-hidden="true"></span>
          } @else {
            <span class="dot" aria-hidden="true"></span>
          }
          <b>{{ label(node.id) }}</b>
          <small>{{ stateName(node.id, node.state) }}</small>
        </li>
      }
    </ol>
  `,
})
export class GraphView {
  readonly requestId = input.required<string>();
  readonly status = input.required<string>(); // reload when this changes (status and action)

  private api = inject(ApiService);
  readonly nodes = signal<GraphNode[]>([]);

  constructor() {
    effect((onCleanup) => {
      this.status();
      const sub = this.api.graph(this.requestId()).subscribe((g) => this.nodes.set(g.nodes));
      onCleanup(() => sub.unsubscribe());
    });
  }

  isGate(id: string) {
    return id.includes('gate');
  }

  // Plain words in place of the graph's internal step names.
  label(id: string) {
    if (this.isGate(id)) return 'Approval gate';
    if (id.includes('start')) return 'Received';
    if (id.includes('end')) return 'Finished';
    if (id === 'propose_refund') return 'Proposed';
    const words = id.replace(/_node$/, '').replace(/_/g, ' ');
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  stateName(id: string, state: string) {
    if (id.includes('end') && state === 'rejected') return 'Not run';
    if (id.includes('end') && state === 'paused') return 'Waiting for agent';
    const names: Record<string, string> = { done: 'Done', paused: 'Waiting', pending: 'Not yet', rejected: 'Stopped' };
    return names[state] ?? state;
  }
}
