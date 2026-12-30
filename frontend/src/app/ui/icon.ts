// One set of line icons for the whole app.
import { Component, computed, input } from '@angular/core';

const PATHS: Record<string, string> = {
  home: 'M4 11 12 4l8 7M6 10v10h4v-6h4v6h4V10',
  check: 'M4 4h16v16H4ZM8 12l3 3 5-6',
  layers: 'M12 3 3 8l9 5 9-5ZM3 12l9 5 9-5M3 16l9 5 9-5',
  shield: 'M12 3 5 6v5c0 5 3 8 7 10 4-2 7-5 7-10V6ZM9 11.500l2.500 2.500 4-4.500',
  log: 'M5 3h14v14l-4 4H5ZM15 21v-4h4M8 8h8M8 12h8M8 16h4',
  team: 'M9 11a3.500 3.500 0 1 0 0-7 3.500 3.500 0 0 0 0 7ZM2.500 20c0-3.500 3-5.500 6.500-5.500s6.500 2 6.500 5.500M16 11a3 3 0 0 0 0-6M17 14.500c2.700.400 4.500 2.400 4.500 5.500',
  chart: 'M4 20V4M4 20h16M8 16v-5M12 16V7M16 16v-8',
  gear: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M19 5l-2 2M7 17l-2 2',
  search: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM16 16l4 4',
  bell: 'M6 16V11a6 6 0 0 1 12 0v5l2 2H4ZM10 21h4',
  chevron: 'm6 9 6 6 6-6',
  arrow: 'M5 12h14M13 6l6 6-6 6',
  back: 'M19 12H5M11 6l-6 6 6 6',
  lock: 'M6 11h12v9H6ZM8.500 11V8a3.500 3.500 0 0 1 7 0v3',
  edit: 'm4 20 1-4L16 5l3 3L8 19ZM14 7l3 3',
  person: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM5 20c0-3.500 3-5.500 7-5.500s7 2 7 5.500',
  doc: 'M5 4h14v16H5ZM8 9h8M8 13h8M8 17h5',
  code: 'm8 7-5 5 5 5M16 7l5 5-5 5M14 5l-4 14',
  refund: 'M5 5v5h5M5.500 10a7 7 0 1 1 0 5',
  box: 'm12 3 8 4v10l-8 4-8-4V7ZM4 7l8 4 8-4M12 11v10',
  pin: 'M12 21s-7-6-7-11a7 7 0 0 1 14 0c0 5-7 11-7 11ZM12 12a2.500 2.500 0 1 0 0-5 2.500 2.500 0 0 0 0 5Z',
  spark: 'M12 3c1 5 4 8 9 9-5 1-8 4-9 9-1-5-4-8-9-9 5-1 8-4 9-9Z',
  terminal: 'M3 4h18v16H3ZM7 9l3 3-3 3M13 15h4',
  high: 'M8 3h8l5 5v8l-5 5H8l-5-5V8Z',
  medium: 'M12 4 22 20H2Z',
  low: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z',
  tick: 'm5 13 4 4L19 7',
};

@Component({
  selector: 'app-icon',
  template: `<svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="d()" /></svg>`,
})
export class Icon {
  readonly name = input.required<string>();
  readonly d = computed(() => PATHS[this.name()] ?? PATHS['doc']);
}

export function actionIcon(tool: string): string {
  if (tool.includes('refund') || tool.includes('credit')) return 'refund';
  if (tool.includes('replace') || tool.includes('part')) return 'box';
  if (tool.includes('visit') || tool.includes('address')) return 'pin';
  return 'doc';
}
