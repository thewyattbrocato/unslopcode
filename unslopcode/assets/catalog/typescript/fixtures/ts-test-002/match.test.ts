import { it, test } from "vitest";
import { addItem } from "./cart";
it("adds an item", () => { // HIT
  addItem({ sku: "a1", quantity: 1 });
});
test("adds two items", async function () { // HIT
  await addItem({ sku: "a1", quantity: 2 });
});
test("reports progress", async (t) => { // HIT
  addItem({ sku: "a1", quantity: 1 });
});
