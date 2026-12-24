// Draws the workflow as a row of steps. Enough for a straight-line graph;
// use a graph library (e.g. Cytoscape) once workflows branch.
import { Component, effect, inject, input, signal } from '@angular/core';
import { ApiService, GraphNode } from './api.service';

@Component({
  selector: 'app-graph',
  template: `
    <ol class="graph">
      @for (node of nodes(); track node.id) {
        <li [class]="node.state">{{ label(node.id) }} <small>{{ node.state }}</small></li>
      }
    </ol>
  `,
})
export class GraphView {
  readonly requestId = input.required<string>();
  readonly status = input.required<string>(); // reload when this changes

  private api = inject(ApiService);
  readonly nodes = signal<GraphNode[]>([]);

  constructor() {
    effect((onCleanup) => {
      this.status();
      const sub = this.api.graph(this.requestId()).subscribe((g) => this.nodes.set(g.nodes));
      onCleanup(() => sub.unsubscribe());
    });
  }

  label(id: string) {
    return id.replace(/__/g, '').replace(/_/g, ' ');
  }
}
