import { formatPrice } from "./format.js";

export const CURRENCY = "EUR";

export function checkout(total: number): string {
  return formatPrice(total);
}
