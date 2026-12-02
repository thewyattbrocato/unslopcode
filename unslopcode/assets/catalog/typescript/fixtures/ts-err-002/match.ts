export function refresh(load: () => Promise<void>): void {
  load().catch(() => {}); // HIT
  load().catch((error) => {}); // HIT
  load().catch(function () {}); // HIT
  load().catch(() => undefined); // HIT
}
