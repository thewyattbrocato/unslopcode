# Agent-written fixture. Look-alikes that are not the builtins eval or exec.
import ast
import operator

OPERATIONS = {"add": operator.add, "sub": operator.sub}


def parse_literal(text):
    return ast.literal_eval(text)


def apply(name, left, right):
    return OPERATIONS[name](left, right)


def score(model, frame, cursor, query, params):
    model.eval()
    total = frame.eval("a + b")
    cursor.execute(query, params)
    return total
