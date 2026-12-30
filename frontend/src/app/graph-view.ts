// Draws the workflow as a row of gates. Enough for a straight-line graph;
// use a graph library (e.g. Cytoscape) once workflows branch.
import { Component, effect, inject, input, signal } from '@angular/core';
import { ApiService, GraphNode } from './api.service';
import { GateKind, GateMark } from './ui/gates';

@Component({
  selector: 'app-graph',
  imports: [GateMark],
  template: `
    <ol class="track">
      @for (node of nodes(); track node.id) {
        <li [class]="node.state" [class.gate]="isGate(node.id)">
          <app-gate-mark [kind]="kind($index)" />
          <b>{{ label(node.id) }}</b>
          <small>{{ node.text ?? stateName(node.state) }}</small>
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

  // First step proposes, the approval step reviews, the last one executes.
  kind(index: number): GateKind {
    const node = this.nodes()[index];
    if (this.isGate(node.id)) return 'review';
    return node.id.includes('end') ? 'execute' : 'propose';
  }

  isGate(id: string) {
    return id.includes('gate');
  }

  // Plain words in place of the graph's internal step names.
  label(id: string) {
    if (this.isGate(id)) return 'Approval gate';
    if (id.includes('start')) return 'Received';
    if (id.includes('end')) return 'Action';
    if (id === 'propose_refund') return 'Proposed';
    const words = id.replace(/_node$/, '').replace(/_/g, ' ');
    return words.charAt(0).toUpperCase() + words.slice(1);
  }

  // The server words the gate and the last step; this covers the plain steps before them.
  stateName(state: string) {
    const names: Record<string, string> = { done: 'Done', paused: 'Waiting', pending: 'Not yet', rejected: 'Stopped' };
    return names[state] ?? state;
  }
}
