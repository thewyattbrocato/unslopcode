export function total(prices: number[]): number {
  debugger; // HIT
  return prices.reduce((sum, price) => sum + price, 0);
}
