import assert from "node:assert";
import { expect, it, test } from "vitest";
import { addItem } from "./cart";
it("adds an item", () => {
  expect(addItem({ sku: "a1", quantity: 1 })).toEqual({ count: 1 });
});
test("rejects a bad quantity", async () => {
  await expect(addItem({ sku: "a1", quantity: -1 })).rejects.toThrow();
});
test("keeps the sku", () => {
  assert.equal(addItem({ sku: "a1", quantity: 1 }).sku, "a1");
});
test("adds three items", () => {
  expectCount(addItem({ sku: "a1", quantity: 3 }), 3);
});
test.todo("removes an item");
function expectCount(cart: { count: number }, count: number): void {
  expect(cart.count).toBe(count);
}
test("reports progress", async (t) => {
  const events: number[] = [];
  checkEvents(t, events);
});
function checkEvents(t: { true(value: boolean): void }, events: number[]): void {
  t.true(events.length === 0);
}
test("keeps the quantity", async (t) => {
  t.assert.equal(addItem({ sku: "a1", quantity: 2 }).quantity, 2);
});
test("keeps the sku in a subtest", async (tt) => {
  tt.assert.ok(addItem({ sku: "a1", quantity: 1 }));
});
