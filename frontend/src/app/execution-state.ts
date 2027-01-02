// Approved is not the same as done, so say which one it is, and who says so.
export function executionLabel(status: string, source?: string | null): string {
  if (status === 'DONE') {
    const done: Record<string, string> = {
      service: 'Confirmed by the action service',
      agent: 'Agent reported success',
      admin: 'Marked done by an admin',
    };
    return done[source ?? ''] ?? 'Done, source not recorded';
  }
  if (status === 'FAILED') {
    if (source === 'agent') return 'Agent reported failure';
    if (source === 'admin') return 'Marked not done by an admin';
  }
  const labels: Record<string, string> = {
    NOT_RUN: 'Not run',
    RUNNING: 'Running',
    WAITING_FOR_AGENT: 'Approved, waiting for the agent',
    SIMULATED: 'Simulated: nothing was sent',
    FAILED: 'Failed',
    UNKNOWN: 'Not confirmed',
    RETRY_SCHEDULED: 'Will be tried again',
    DEAD_LETTER: 'Gave up: nothing was sent',
  };
  return labels[status] ?? status;
}

// The API keeps UNKNOWN for a given-up request; nothing was sent, so do not call it unknown.
export function shownStatus(r: { status: string; execution_status: string }): string {
  return r.status === 'UNKNOWN' && r.execution_status === 'DEAD_LETTER' ? 'GAVE UP' : r.status;
}
