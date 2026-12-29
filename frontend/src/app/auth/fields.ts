// A labelled input with an icon, and for passwords a button that shows what was typed.
import { Component, computed, ElementRef, input, output, signal, viewChild } from '@angular/core';

const ICONS: Record<string, string> = {
  person: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM5 20c0-3.5 3-5.5 7-5.5s7 2 7 5.5',
  mail: 'M4 6h16v12H4ZM4 7l8 6 8-6',
  lock: 'M6 11h12v9H6ZM8.5 11V8a3.5 3.5 0 0 1 7 0v3M12 14.5v2',
  building: 'M5 20V5h9v15M14 10h5v10M3 20h18M8 8h3M8 12h3M8 16h3',
  link: 'M10 14l4-4M8.5 11 6 13.5a3.2 3.2 0 0 0 4.5 4.5l2.5-2.5M15.500 13 18 10.500A3.200 3.200 0 0 0 13.500 6L11 8.500',
  layers: 'M12 4 3 9l9 5 9-5ZM3 14l9 5 9-5',
};

@Component({
  selector: 'app-field',
  template: `
    <label [for]="id">{{ label() }}</label>
    <div class="box">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path [attr.d]="path()" /></svg>
      <input
        #box
        [id]="id"
        [type]="type() === 'password' && shown() ? 'text' : type()"
        [placeholder]="placeholder()"
        [attr.autocomplete]="autocomplete()"
        [readOnly]="locked()"
        [value]="start()"
        (input)="typed.emit(box.value)"
      />
      @if (type() === 'password') {
        <button type="button" class="eye" [attr.aria-pressed]="shown()"
                [attr.aria-label]="(shown() ? 'Hide ' : 'Show ') + label().toLowerCase()" (click)="shown.set(!shown())">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M2 12s3.500-6 10-6 10 6 10 6-3.500 6-10 6-10-6-10-6ZM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z" />
          </svg>
        </button>
      }
    </div>
  `,
})
export class Field {
  private static count = 0;
  readonly id = `field-${++Field.count}`;
  readonly label = input.required<string>();
  readonly icon = input('person');
  readonly type = input('text');
  readonly placeholder = input('');
  readonly autocomplete = input('off');
  readonly locked = input(false);
  readonly start = input('');
  readonly typed = output<string>();
  readonly shown = signal(false);
  readonly path = computed(() => ICONS[this.icon()]);
  private box = viewChild.required<ElementRef<HTMLInputElement>>('box');

  value() {
    return this.box().nativeElement.value;
  }
}
