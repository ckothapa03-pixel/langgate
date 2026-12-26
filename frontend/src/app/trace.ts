// Gives every API call a W3C trace ID, so a click can be followed into the server traces.
import { HttpInterceptorFn } from '@angular/common/http';

function hex(bytes: number) {
  return Array.from(crypto.getRandomValues(new Uint8Array(bytes)), (b) =>
    b.toString(16).padStart(2, '0'),
  ).join('');
}

export const traceInterceptor: HttpInterceptorFn = (req, next) => {
  if (!req.url.startsWith('/api/')) return next(req);
  return next(req.clone({ setHeaders: { traceparent: `00-${hex(16)}-${hex(8)}-01` } }));
};
