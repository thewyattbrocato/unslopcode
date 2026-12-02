import { formatPrice } from "./format.js";

export function checkout(total: number): string {
  return formatPrice(total);
}
