// The three gates: propose, review, execute, with the orange path through them. Drawn in an
// isometric projection, so one definition serves the home page, the overview and a request.
import { Component, computed, input } from '@angular/core';
import { Icon } from './icon';

const FRAME = 'M-64 0V-206q0-18 18-18H46q18 0 18 18V0H40V-132H-40V0Z';
const BARS = [-24, -8, 8, 24].map((x) => `M${x}-132V0`).join('');

export type GateKind = 'propose' | 'review' | 'execute';
const KINDS: Record<GateKind, { icon: string; word: string }> = {
  propose: { icon: 'doc', word: 'Propose' },
  review: { icon: 'person', word: 'Review' },
  execute: { icon: 'shield', word: 'Execute' },
};

/** One gate on its platform, standing on the point (0, 0). */
@Component({
  selector: 'g[appGate]',
  imports: [Icon],
  template: `
    <svg:path class="plate-side" d="M-147-30V-10L43 100l104-60V20L43 80Z" />
    <svg:path class="plate" d="M-147-30-43-90 147 20 43 80Z" />
    <svg:g transform="translate(17 -10) matrix(.866 .5 0 1 0 0)"><svg:path class="frame-side" [attr.d]="frame" /></svg:g>
    <svg:g transform="matrix(.866 .5 0 1 0 0)">
      <svg:path class="frame-face" [attr.d]="frame" />
      @if (kind() === 'review') {
        <svg:path class="bars" [attr.d]="bars" />
      }
      @if (words()) {
        <svg:text class="gate-word" x="0" y="-182" text-anchor="middle">{{ meta().word }}</svg:text>
        <svg:foreignObject x="-17" y="-172" width="34" height="34"><app-icon [name]="meta().icon" /></svg:foreignObject>
      } @else {
        <svg:foreignObject x="-27" y="-206" width="54" height="54"><app-icon [name]="meta().icon" /></svg:foreignObject>
      }
    </svg:g>
  `,
})
export class Gate {
  readonly kind = input.required<GateKind>({ alias: 'appGate' });
  readonly words = input(false);
  readonly frame = FRAME;
  readonly bars = BARS;
  readonly meta = computed(() => KINDS[this.kind()]);
}

export interface GateStat {
  value: string;
  label: string;
  hot?: boolean;
}

@Component({
  selector: 'app-gates',
  imports: [Gate],
  template: `
    <svg [attr.viewBox]="stats() ? '0 20 1200 330' : '0 0 700 450'" role="img" [attr.aria-label]="summary()">
      @if (stats(); as s) {
        <path class="floor" d="M0 210 120 160M180 350l230-90M370 260v40M590 320l150-60M760 260v40M950 330l130-50M1050 150l150 60" />
        @for (kind of kinds; track kind; let i = $index) {
          <g [attr.transform]="'translate(' + (210 + i * 355) + ' 260) scale(.88)'"><g [appGate]="kind"></g></g>
          <text class="stat" [class.hot]="s[i].hot" [attr.x]="290 + i * 355" y="96">{{ s[i].value }}</text>
          <text class="stat-label" [attr.x]="292 + i * 355" y="128">{{ s[i].label }}</text>
        }
        <path class="way-glow" [attr.d]="flat" /><path class="way" pathLength="100" [attr.d]="flat" /><path class="way-pulse" pathLength="100" [attr.d]="flat" />
        <g class="arrived" transform="translate(1150 232)"><circle r="21" /><path d="m-9 0 6 7 12-13" /></g>
      } @else {
        <path class="floor" d="M20 210 170 150M95 425l210-85M330 430l120-50M430 70l120-50 90 35M560 380l130-60M10 350l80 40" />
        @for (kind of kinds; track kind; let i = $index) {
          <g [attr.transform]="'translate(' + (215 + i * 160) + ' ' + (328 - i * 34) + ')'"><g [appGate]="kind" [words]="true"></g></g>
        }
        <path class="way-glow" [attr.d]="rising" /><path class="way" pathLength="100" [attr.d]="rising" /><path class="way-pulse" pathLength="100" [attr.d]="rising" />
        <g class="arrived" transform="translate(660 186)"><circle r="21" /><path d="m-9 0 6 7 12-13" /></g>
      }
    </svg>
  `,
})
export class Gates {
  readonly stats = input<GateStat[] | null>(null);
  readonly kinds: GateKind[] = ['propose', 'review', 'execute'];
  readonly flat = 'M110 262C180 262 190 230 260 228s120 22 200 18 110-30 190-28 130 26 210 22 120-12 180-10l90 2';
  readonly rising = 'M0 362C70 348 140 326 180 312s40-52 88-58 90-2 140-12 80-12 120-12 130-32 188-42';
  readonly summary = computed(() => {
    const s = this.stats();
    return s ? s.map((x) => `${x.value} ${x.label}`).join(', ') : 'An action passes through three gates: propose, review, execute';
  });
}

/** A single small gate, for the progress of one request. */
@Component({
  selector: 'app-gate-mark',
  imports: [Gate],
  template: `<svg viewBox="-150 -250 300 360" aria-hidden="true"><g [appGate]="kind()"></g></svg>`,
})
export class GateMark {
  readonly kind = input.required<GateKind>();
}
