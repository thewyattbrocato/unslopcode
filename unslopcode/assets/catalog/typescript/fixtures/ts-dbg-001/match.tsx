export function Total({ prices }: { prices: number[] }) {
  debugger; // HIT
  return <p>{prices.reduce((sum, price) => sum + price, 0)}</p>;
}
