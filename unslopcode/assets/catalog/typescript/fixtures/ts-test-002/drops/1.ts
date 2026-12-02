it("sums", () => {
  expectTotal(sum([1, 2]), 3);
});

function expectTotal(actual: number, expected: number) {
  if (actual !== expected) throw new Error("mismatch");
}
