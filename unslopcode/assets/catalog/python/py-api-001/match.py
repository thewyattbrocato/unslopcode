def send(message, urgent: bool, retry=False):  # hit
    return message, urgent, retry


def archive(path):
    return path


send("hi", True, False)  # hit
