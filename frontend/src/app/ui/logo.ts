// The LangGate mark: gates with the execution path running through them.
import { Component, input } from '@angular/core';

@Component({
  selector: 'app-logo',
  template: `
    <svg viewBox="0 0 64 44" aria-hidden="true">
      @if (variant() === 'arches') {
        <path class="frame" d="M8 40V18a8 8 0 0 1 16 0v22h-4.500V19a3.500 3.500 0 0 0-7 0v21ZM24 40V12a8.500 8.500 0 0 1 17 0v28h-4.500V13a4 4 0 0 0-8 0v27ZM41 40V18a8 8 0 0 1 16 0v22h-4.500V19a3.500 3.500 0 0 0-7 0v21Z" />
        <path class="way" d="M1 41C14 40 20 30 34 28s22 1 29-3" />
      } @else {
        <path class="edge" d="M10 38V12l12-5v31M16 36V15l6-2M38 36V8l13-5v35M44 34V11l7-3" />
        <path class="way" d="M2 31c10 2 16-4 26-6s20-1 34-7" />
      }
    </svg>
    <span>LangGate</span>
  `,
})
export class Logo {
  readonly variant = input<'frames' | 'arches'>('frames');
}
