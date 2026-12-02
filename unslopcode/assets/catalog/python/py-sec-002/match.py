# Agent-written fixture.
def compute(expression):
    return eval(expression)  # hit


def run_plugin(source, namespace):
    exec(source, namespace)  # hit
