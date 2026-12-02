// Agent-written fixture.
/* global setTimeout */
export function compute(expression) {
  return eval(expression); // HIT
}

export function compile(body) {
  return new Function("input", body); // HIT
}

export function later(code) {
  setTimeout("run(" + code + ")", 10); // HIT
}
