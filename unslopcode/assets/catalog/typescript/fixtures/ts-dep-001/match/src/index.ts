import { z } from "zod";
import { parseFast } from "fast-csv-parse-lite"; // HIT
import { toCents } from "./money-utils.js"; // HIT

const Row = z.object({ price: z.string() });

export function load(raw: string): number[] {
  return parseFast(raw).map((row: unknown) => toCents(Row.parse(row).price));
}
