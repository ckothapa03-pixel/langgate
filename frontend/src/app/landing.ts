// The public home page.
import { Component, inject } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Gates } from './ui/gates';
import { Icon } from './ui/icon';
import { Logo } from './ui/logo';

const REPO = 'https://github.com/ckothapa03-pixel/langgate';

@Component({
  selector: 'app-landing',
  imports: [Gates, Icon, Logo, RouterLink],
  template: `
    <header class="top">
      <a routerLink="/"><app-logo /></a>
      <nav aria-label="Site">
        <button (click)="go('product')">Product</button>
        <button (click)="go('how')">How it works</button>
        <button (click)="go('developers')">Developers</button>
        <a [href]="repo + '#readme'" target="_blank" rel="noopener">Documentation</a>
      </nav>
      <div class="ends">
        <a class="btn" routerLink="/signin">Sign in</a>
        <a class="btn solid" routerLink="/signup">Get started</a>
      </div>
    </header>

    <main>
      <section class="hero">
        <div>
          <p class="tag">AI Governance Platform</p>
          <h1>Agents propose.<br /><em>You decide.</em></h1>
          <p class="lead">Run AI agents with real autonomy, under human control. Review, approve, and govern every important action across your tools, data, and business systems.</p>
          <div class="actions">
            <a class="btn solid big" routerLink="/signup">Get started free <app-icon name="arrow" /></a>
            <a class="btn big" [href]="repo" target="_blank" rel="noopener">View on GitHub</a>
          </div>
          <ul class="ticks">
            @for (t of ['Human-in-the-loop', 'Secure by design', 'Developer friendly']; track t) {
              <li><app-icon name="tick" />{{ t }}</li>
            }
          </ul>
        </div>
        <app-gates />
      </section>

      <section class="pillars" id="product">
        @for (p of pillars; track p.title) {
          <article><app-icon [name]="p.icon" /><h2>{{ p.title }}</h2><p>{{ p.text }}</p></article>
        }
      </section>

      <section class="flow" id="how">
        <div>
          <h2>From intent to a governed action.</h2>
          <p>A simple, reliable flow for building and running responsible AI agents.</p>
          <a class="btn warm" [href]="repo + '#readme'" target="_blank" rel="noopener">See how it works <app-icon name="arrow" /></a>
        </div>
        <ol>
          @for (s of steps; track s.title; let i = $index) {
            <li>
              <svg viewBox="0 0 140 110" aria-hidden="true">
                <path class="plate-side" d="M10 72v12l60 24 60-24V72L70 96Z" /><path class="plate" d="M10 72 70 48l60 24-60 24Z" />
                <rect class="frame-face" x="42" y="12" width="56" height="58" rx="12" />
                <foreignObject x="54" y="25" width="32" height="32"><app-icon [name]="s.icon" /></foreignObject>
              </svg>
              <h3>{{ i + 1 }}. {{ s.title }}</h3><p>{{ s.text }}</p>
            </li>
          }
        </ol>
      </section>

      <section class="build" id="developers">
        <figure aria-label="Python example">
          <span class="lights" aria-hidden="true"><i></i><i></i><i></i></span>
          <pre tabindex="0"><code><b>from</b> langgate_sdk.client <b>import</b> LangGateClient

gate = LangGateClient(<s>"https://gate.example.com"</s>, key)
gate.submit(<s>"invoice-42"</s>, <s>"create_invoice"</s>,
            <s>"Create an invoice for ACME"</s>, args)

result = gate.wait(<s>"invoice-42"</s>)   <u># you decide</u>
<b>if</b> result[<s>"status"</s>] <b>in</b> (<s>"APPROVED"</s>, <s>"EDITED"</s>):
    run(result[<s>"args"</s>])             <u># runs after approval</u></code></pre>
        </figure>
        <div>
          <h2>Build governed agents, with a few lines of code.</h2>
          <p>A small Python client sends an action, waits for your decision, and reports the result.</p>
          <div class="actions">
            <a class="btn solid big" [href]="repo + '/tree/main/docs'" target="_blank" rel="noopener">Read the docs <app-icon name="arrow" /></a>
            <a class="btn big" [href]="repo" target="_blank" rel="noopener">View on GitHub</a>
          </div>
        </div>
      </section>
    </main>

    <footer class="foot">
      <app-logo />
      <a [href]="repo + '/blob/main/LICENSE'" target="_blank" rel="noopener">Open source under MIT License</a>
    </footer>
  `,
})
export class Landing {
  readonly repo = REPO;
  readonly pillars = [
    { icon: 'log', title: 'AI Action Approval', text: 'Let agents take initiative, while you review and approve high-impact actions.' },
    { icon: 'person', title: 'Human Oversight', text: 'Keep a human in control with clear context, risks, and the exact values to be sent.' },
    { icon: 'shield', title: 'Security & Governance', text: 'Enforce policies, track every action, and maintain a complete, auditable history.' },
    { icon: 'code', title: 'Developer Workflow', text: 'Connect your own agents with a small client and one key for each of them.' },
  ];
  readonly steps = [
    { icon: 'terminal', title: 'Define', text: 'Describe the goal and tools.' },
    { icon: 'spark', title: 'Propose', text: 'Agent suggests an action.' },
    { icon: 'person', title: 'Approve', text: 'You review and decide.' },
    { icon: 'check', title: 'Execute', text: 'The approved action runs safely.' },
  ];

  constructor() {
    // The server sends a failed Google, GitHub or single sign-on back to "/".
    if (location.search.includes('sso_error')) {
      inject(Router).navigateByUrl('/signin' + location.search, { replaceUrl: true });
    }
  }

  go(id: string) {
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth' });
  }
}
