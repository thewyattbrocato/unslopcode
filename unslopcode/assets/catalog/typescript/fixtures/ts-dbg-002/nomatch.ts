import { logger } from "./logger";
export function total(prices: number[]): number {
  if (prices.length === 0) {
    console.warn("no prices");
    console.error(new Error("empty"));
  }
  logger.log("total computed");
  return prices.length;
}
