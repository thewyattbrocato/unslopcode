export function refresh(load: () => Promise<void>, report: (e: unknown) => void): void {
  load().catch(report);
  load().catch((error) => report(error));
  load().catch(() => {
    // Refresh is best effort; the next tick retries.
  });
  load().then(() => {});
}
