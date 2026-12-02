class ConfigError(Exception):
    pass


def parse_port(text):
    try:
        return int(text)
    except ValueError:
        raise ConfigError(f"not a port number: {text!r}")  # hit
