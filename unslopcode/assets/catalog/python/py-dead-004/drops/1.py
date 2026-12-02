import handlers


def run():
    name = "on_refund"
    return getattr(handlers, name)()


def on_refund():
    return 1


run()
