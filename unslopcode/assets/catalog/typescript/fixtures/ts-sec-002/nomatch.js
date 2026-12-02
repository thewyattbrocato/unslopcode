// Agent-written fixture. Look-alikes: JSON.parse, a lookup table, a callback timer and methods named eval.
/* global setTimeout */
const OPERATIONS = { add: (a, b) => a + b, sub: (a, b) => a - b };

export function parse(text) {
  return JSON.parse(text);
}

export function apply(name, left, right) {
  return OPERATIONS[name](left, right);
}

export function later(run) {
  setTimeout(() => run(), 10);
}

export function score(model, frame) {
  model.eval();
  return frame.eval("a + b");
}
