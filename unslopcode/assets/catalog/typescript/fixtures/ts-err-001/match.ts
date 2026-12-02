export function loadConfig(read: () => string): string {
  try {
    return read();
  } catch (error) {} // HIT
  try {
    return read();
  } catch {} // HIT
  return "";
}
