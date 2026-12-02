import { describe, expect, it, test } from "vitest";
describe.only("cart", () => { // HIT
  it.only("adds an item", () => { // HIT
    expect(1 + 1).toBe(2);
  });
  test.only.each([1, 2])("keeps %i", (n) => { // HIT
    expect(n).toBeGreaterThan(0);
  });
});
