export function refresh(load) {
  load().catch(() => null); // HIT
}
