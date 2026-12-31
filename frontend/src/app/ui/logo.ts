// The official LangGate logo. Every screen draws it through this component.
// The geometry and colours are copied from docs/brand/*.svg: do not redraw or restyle the mark.
import { Component, input } from '@angular/core';

@Component({
  selector: 'app-logo',
  host: { '[attr.data-surface]': 'surface()' },
  template: `
    <svg [attr.viewBox]="surface() === 'dark' ? '-4 -4 24 24' : '0 0 16 16'" aria-hidden="true" focusable="false">
      @if (surface() === 'dark') {
        <svg:rect x="-4" y="-4" width="24" height="24" rx="3.5" fill="#fff" />
      }
      <path fill="#000" d="M0 0H2V10A1.66667 1.66667 0 0 0 4.22883 12.40565L6 11.27729V16H0ZM4 0H16V16H14V12H10V10H14V2H6V7.32500L4 8.59914Z" />
      <path fill="#ED491C" transform="translate(3.33333 11) rotate(-32.5)" d="M0-1H10.27V1H0A1 1 0 0 1 0-1Z" />
    </svg>
    <span>LangGate</span>
  `,
})
export class Logo {
  /** The background behind the logo: dark gets the white tile, light gets the transparent mark. */
  readonly surface = input<'dark' | 'light'>('dark');
}
