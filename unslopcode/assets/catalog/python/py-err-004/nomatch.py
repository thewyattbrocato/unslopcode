class ConfigError(Exception):
    pass


def parse_port(text):
    try:
        return int(text)
    except ValueError as error:
        raise ConfigError(f"not a port number: {text!r}") from error


def parse_flag(text):
    try:
        return {"on": True, "off": False}[text]
    except KeyError:
        raise ConfigError(f"expected on or off, got {text!r}") from None


def parse_or_retry(text, retry):
    try:
        return int(text)
    except ValueError:
        if retry:
            return parse_or_retry(text.strip(), retry=False)
        raise
