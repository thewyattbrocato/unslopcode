import { formatPrice } from "./format.js";
import { LEGACY } from "./legacy.js";

export function checkout(total: number): string {
  return `${LEGACY} ${formatPrice(total)}`;
}
