class ConfigError(Exception):
    pass


def load(path):
    try:
        return open(path).read()
    except Exception as err:
        raise ConfigError(path) from err
