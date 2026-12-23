// Listens for server events. Uses fetch instead of EventSource so the token
// travels in a header, not in the URL where it would end up in server logs.
import { inject, Injectable } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { AuthService } from './auth.service';

@Injectable({ providedIn: 'root' })
export class EventsService {
  private auth = inject(AuthService);

  // Calls onChange on every event and after every (re)connect. Returns a stop function.
  listen(onChange: () => void): () => void {
    const abort = new AbortController();
    void this.run(onChange, abort.signal);
    return () => abort.abort();
  }

  private async run(onChange: () => void, signal: AbortSignal) {
    while (!signal.aborted) {
      try {
        const res = await fetch('/api/v1/events/stream', {
          headers: { Authorization: `Bearer ${this.auth.token}` },
          signal,
        });
        if (res.status === 401) {
          await firstValueFrom(this.auth.refresh()).catch(() => this.auth.clear());
        } else if (res.ok && res.body) {
          onChange(); // catch up on anything missed while disconnected
          const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
          let buffer = '';
          for (let chunk = await reader.read(); !chunk.done; chunk = await reader.read()) {
            const messages = (buffer + chunk.value).split('\n\n');
            buffer = messages.pop() ?? '';
            if (messages.some((m) => m.startsWith('data:'))) onChange();
          }
        }
      } catch {
        // Network error or stopped; the loop condition decides what happens next.
      }
      await new Promise((resolve) => setTimeout(resolve, 2000));
    }
  }
}
