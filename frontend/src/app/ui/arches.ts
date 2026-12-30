// The stone gateway on the sign-in pages: three arches, the middle one lit for review.
import { Component } from '@angular/core';
import { Icon } from './icon';

@Component({
  selector: 'app-arches',
  imports: [Icon],
  template: `
    <svg viewBox="40 80 560 440" aria-hidden="true">
      <path class="hills" d="M0 400q60-45 130-20t110-10 120 20v40H0Z" />
      <path class="ground" d="M0 455 90 415h550v105H0Z" />
      @for (a of arches; track a.word) {
        <g [attr.transform]="'translate(' + a.x + ' ' + a.y + ') scale(' + a.s + ')'" [class.lit]="a.lit">
          <path class="stone-side" d="M14-6V-220a94 94 0 0 1 188 0V-6Z" />
          <path class="stone" d="M0 0V-220a94 94 0 0 1 188 0V0Z" />
          <path class="opening" d="M22 0V-218a72 72 0 0 1 144 0V0Z" />
          <path class="iron" d="M34 0V-262M54 0V-283M74 0V-290M94 0V-292M114 0V-290M134 0V-283M154 0V-262M22-210H166M22-40H166" />
          <path class="banner" d="M30-22V-160q10 0 16-12h96q6 12 16 12V-22Z" />
          <foreignObject x="76" y="-142" width="36" height="36"><app-icon [name]="a.icon" /></foreignObject>
          <text x="94" y="-66" text-anchor="middle">{{ a.word }}</text>
          <path class="stone" d="M-10 0h38v-22h-38ZM160 0h38v-22h-38ZM-6-206h30v-14H-6ZM164-206h30v-14h-30Z" />
        </g>
      }
      <path class="way-glow" [attr.d]="path" /><path class="way" pathLength="100" [attr.d]="path" />
    </svg>
  `,
})
export class Arches {
  readonly arches = [
    { word: 'Propose', icon: 'log', x: 66, y: 418, s: 0.66, lit: false },
    { word: 'Review', icon: 'person', x: 190, y: 430, s: 0.85, lit: true },
    { word: 'Execute', icon: 'arrow', x: 354, y: 446, s: 1.06, lit: false },
  ];
  readonly path = 'M0 512C90 480 210 490 300 480s40-22-20-30-40-18 10-24 20-12 -20-4';
}
