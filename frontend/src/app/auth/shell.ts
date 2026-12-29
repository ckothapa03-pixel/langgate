// The frame shared by the signed-out pages: header, network backdrop, card and footer.
import { Component } from '@angular/core';
import { RouterLink } from '@angular/router';

@Component({
  selector: 'app-auth-shell',
  imports: [RouterLink],
  template: `
    <header>
      <a class="logo" routerLink="/signin"><span class="badge" aria-hidden="true">L</span>LangGate</a>
      <nav>
        <a href="https://github.com/ckothapa03-pixel/langgate#readme" target="_blank" rel="noopener">Documentation</a>
        <a class="outline" routerLink="/signin">Sign in</a>
      </nav>
    </header>

    <main>
      <svg class="network" viewBox="0 0 1600 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
        <path d="M230 270 360 245 570 320 480 345 380 480 225 275M230 270 500 480 380 480M360 245 340 470 420 540 480 345 500 480 560 590
                 M200 600 420 540 410 675 200 600M420 540 640 590 480 345M1000 120 1230 150 1100 215 1000 120M1100 215 1145 315 1230 150 1375 330
                 1145 315 1000 270M1145 315 1065 395 1000 360M1145 315 1250 490 1085 505 1065 395M1250 490 1380 555M1085 505 1330 570" />
        <g>
          <circle cx="230" cy="270" r="5" /><circle cx="360" cy="245" r="6" /><circle cx="480" cy="345" r="6" />
          <circle cx="225" cy="375" r="5" /><circle cx="340" cy="470" r="6" /><circle cx="500" cy="480" r="5" />
          <circle cx="420" cy="540" r="6" /><circle cx="200" cy="600" r="6" /><circle cx="410" cy="675" r="6" />
          <circle cx="1230" cy="150" r="6" /><circle cx="1100" cy="215" r="6" /><circle cx="1145" cy="315" r="6" />
          <circle cx="1375" cy="330" r="6" /><circle cx="1065" cy="395" r="6" /><circle cx="1250" cy="490" r="6" />
          <circle cx="1085" cy="505" r="5" /><circle cx="1380" cy="555" r="5" />
        </g>
      </svg>
      <div class="card"><ng-content /></div>
    </main>

    <footer>
      <span>LangGate</span><span aria-hidden="true">·</span>
      <a href="https://github.com/ckothapa03-pixel/langgate/blob/main/LICENSE" target="_blank" rel="noopener">Open source under MIT License</a>
      <span aria-hidden="true">·</span>
      <a href="https://github.com/ckothapa03-pixel/langgate" target="_blank" rel="noopener">GitHub</a>
    </footer>
  `,
})
export class AuthShell {}
