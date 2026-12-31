// Where the signed-in user is. Kept in the address bar after "#/", so the browser's
// Back button and links to one request work.
import { Component, inject, Injectable, input, signal } from '@angular/core';
import { Icon } from './ui/icon';

@Injectable({ providedIn: 'root' })
export class Nav {
  readonly path = signal<string[]>(read());
  private asked = location.hash.startsWith('#/') ? location.hash : ''; // a link opened before signing in

  constructor() {
    addEventListener('hashchange', () => this.path.set(read()));
  }

  go(...parts: string[]) {
    location.hash = '/' + parts.map(encodeURIComponent).join('/');
    this.path.set(read());
  }

  /** Like go, without adding to the Back history. */
  replace(...parts: string[]) {
    history.replaceState(history.state, '', '#/' + parts.map(encodeURIComponent).join('/'));
    this.path.set(read());
  }

  restore(hash: string) {
    history.replaceState(history.state, '', location.pathname + hash);
    this.path.set(read());
  }

  /** The address to return to once signed in, used once. */
  takeAsked() {
    const hash = location.hash.startsWith('#/') ? location.hash : this.asked;
    this.asked = '';
    return hash;
  }

  clear() {
    this.asked = '';
    history.replaceState(history.state, '', location.pathname);
    this.path.set([]);
  }
}

function read(): string[] {
  if (!location.hash.startsWith('#/')) return [];
  return location.hash.slice(2).split('/').filter(Boolean).map((p) => {
    try {
      return decodeURIComponent(p);
    } catch {
      return p;
    }
  });
}

export interface MenuItem {
  id: string;
  name: string;
  hint: string;
  icon: string;
  to?: string[]; // when it lives on another screen
}

/** A screen of choices. Nothing is open until one is picked. */
@Component({
  selector: 'app-menu',
  imports: [Icon],
  template: `
    <ul class="menu">
      @for (item of items(); track item.id) {
        <li>
          <button (click)="open(item)">
            <app-icon [name]="item.icon" />
            <span><b>{{ item.name }}</b><small>{{ item.hint }}</small></span>
          </button>
        </li>
      }
    </ul>
  `,
})
export class Menu {
  private nav = inject(Nav);
  readonly base = input.required<string>();
  readonly items = input.required<MenuItem[]>();

  open(item: MenuItem) {
    this.nav.go(...(item.to ?? [this.base(), item.id]));
  }
}

/** The title of one chosen screen, with the way back to the choices. */
@Component({
  selector: 'app-heading',
  template: `
    <header class="heading">
      @if (back(); as to) {
        <button class="link" (click)="nav.go(to)">‹ Back to {{ parent() }}</button>
      }
      <h1>{{ title() }}</h1>
    </header>
  `,
})
export class Heading {
  readonly nav = inject(Nav);
  readonly title = input.required<string>();
  readonly back = input('');
  readonly parent = input('');
}
