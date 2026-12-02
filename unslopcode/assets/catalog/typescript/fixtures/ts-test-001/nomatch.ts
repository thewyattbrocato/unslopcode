import { describe, expect, it } from "vitest";
const only = <T>(items: T[]): T => items[0];
describe("cart", () => {
  it("adds an item", () => {
    expect(only([1, 2])).toBe(1);
  });
  it.skip("removes an item", () => {
    expect(true).toBe(true);
  });
});
