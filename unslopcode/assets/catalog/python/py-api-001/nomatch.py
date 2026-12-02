def send(message, *, urgent: bool, retry=False):
    return message, urgent, retry


send("hi", urgent=True, retry=False)
send("hi", urgent=False)
