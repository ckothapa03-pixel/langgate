// The frame shared by the signed-out pages: header, the gateway scene and the stone tablet.
import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Arches } from '../ui/arches';
import { Icon } from '../ui/icon';
import { Logo } from '../ui/logo';

@Component({
  selector: 'app-auth-shell',
  imports: [RouterLink, Arches, Icon, Logo],
  template: `
    <header>
      <a routerLink="/"><app-logo variant="arches" /></a>
      <nav>
        <a href="https://github.com/ckothapa03-pixel/langgate#readme" target="_blank" rel="noopener">Documentation</a>
        <a class="pill-link" routerLink="/signin">Sign in</a>
      </nav>
    </header>

    <svg class="branch" viewBox="0 0 420 170" aria-hidden="true">
      <path d="M420 8C340 10 300 60 210 58S90 96 30 120M300 42c-20 30-40 45-80 62M210 58c-20-30-55-42-90-44M350 20c0 40-14 60-34 80" />
      @for (leaf of leaves; track $index) {
        <ellipse [attr.cx]="leaf[0]" [attr.cy]="leaf[1]" rx="11" ry="5" [attr.transform]="'rotate(' + leaf[2] + ' ' + leaf[0] + ' ' + leaf[1] + ')'" />
      }
    </svg>

    <main>
      <aside>
        <p class="slogan">Agents propose.<br />You <span>decide.</span></p>
        <p>A governance platform for AI agents to plan, act, and execute with your approval.</p>
        <ul>
          <li><app-icon name="layers" />Plan with AI agents</li>
          <li><app-icon name="shield" />Review before execution</li>
          <li><app-icon name="check" />Run only what you approve</li>
        </ul>
      </aside>
      <app-arches />
      <div class="card">
        <app-logo variant="arches" class="crest" aria-hidden="true" />
        <ng-content />
      </div>
    </main>

    <footer>
      <a href="https://github.com/ckothapa03-pixel/langgate/blob/main/LICENSE" target="_blank" rel="noopener">Open source under MIT License</a>
      <a href="https://github.com/ckothapa03-pixel/langgate" target="_blank" rel="noopener">GitHub</a>
    </footer>
  `,
})
export class AuthShell {
  // x, y and angle of each leaf along the branch.
  readonly leaves = [
    [384, 14, 30], [362, 28, -40], [338, 16, -20], [322, 52, 60], [306, 88, -50], [330, 96, 35], [298, 34, -55], [276, 66, 40],
    [262, 82, -35], [240, 96, 25], [218, 112, -45], [250, 52, 50], [226, 46, -30], [196, 72, 40], [176, 40, -50], [156, 20, 20],
    [128, 8, -35], [118, 28, 45], [160, 72, -25], [128, 90, 30], [100, 86, -45], [78, 110, 35], [52, 106, -30], [30, 122, 15],
  ];
}
