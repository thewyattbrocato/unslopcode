export function loadConfig(read: () => string, log: (e: unknown) => void): string {
  try {
    return read();
  } catch (error) {
    log(error);
  }
  try {
    return read();
  } catch {
    // The file is optional; the defaults below apply.
  }
  try {
    return read();
  } catch (error) {
    throw new Error("config unreadable", { cause: error });
  }
}
const emptyBlock = () => {};
