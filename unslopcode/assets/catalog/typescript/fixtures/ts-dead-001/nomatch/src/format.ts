export function formatPrice(total: number): string {
  return `${total.toFixed(2)} ${symbol()}`;
}

function symbol(): string {
  return "EUR";
}
