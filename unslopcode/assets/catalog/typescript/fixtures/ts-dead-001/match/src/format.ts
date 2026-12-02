export const CURRENCY = "EUR"; // HIT

export function formatPrice(total: number): string {
  return `${total.toFixed(2)} EUR`;
}

export function formatLegacyPrice(total: number): string { // HIT
  return `EUR ${total}`;
}
