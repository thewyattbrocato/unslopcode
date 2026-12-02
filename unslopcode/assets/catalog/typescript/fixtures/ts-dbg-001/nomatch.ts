const debuggerEnabled = false;
export function total(prices: number[]): number {
  // debugger;
  return debuggerEnabled ? 0 : prices.length;
}
