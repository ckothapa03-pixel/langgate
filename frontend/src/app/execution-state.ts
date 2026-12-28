// Approved is not the same as done, so say which one it is.
export function executionLabel(status: string): string {
  const labels: Record<string, string> = {
    NOT_RUN: 'Not run',
    RUNNING: 'Running',
    WAITING_FOR_AGENT: 'Waiting for the agent to do it',
    DONE: 'Done',
    FAILED: 'Failed',
    UNKNOWN: 'Not confirmed',
    RETRY_SCHEDULED: 'Will be tried again',
    DEAD_LETTER: 'Gave up: nothing was sent',
  };
  return labels[status] ?? status;
}
