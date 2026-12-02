export function total(prices: number[]): number {
  console.log("prices", prices); // HIT
  const sum = prices.reduce((acc, price) => acc + price, 0);
  console.debug(sum); // HIT
  console.trace(); // HIT
  return sum;
}
