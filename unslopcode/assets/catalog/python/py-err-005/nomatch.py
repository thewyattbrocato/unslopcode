"""Handlers in a working order, or that this check cannot decide."""
import json
from legacy import TimeoutError  # a different class from the builtin


class StoreError(Exception):
    pass


class MissingKey(StoreError):
    pass


def specific_first(text):
    try:
        return json.loads(text)
    except ValueError:
        return {}
    except Exception:
        return None


def narrow_then_wide(path):
    try:
        return open(path, encoding="utf-8").read()
    except FileNotFoundError:
        return None
    except PermissionError:
        return None
    except OSError:
        return ""


def wider_later(value):
    try:
        return int(value)
    except Exception:
        return 0
    except BaseException:
        raise


def a_group_that_is_still_reachable(value):
    try:
        return int(value)
    except Exception:
        return 0
    except (ValueError, KeyboardInterrupt):
        raise


def same_class_twice(value):
    try:
        return int(value)
    except ValueError:
        return 0
    except ValueError:
        return -1


def a_name_this_file_rebinds(path):
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return ""
    except TimeoutError:
        return None


def a_class_it_cannot_see(text):
    try:
        return json.loads(text)
    except Exception:
        return None
    except json.JSONDecodeError:
        return {}


def siblings(store, key):
    try:
        return store.get(key)
    except MissingKey:
        return None
    except StoreError:
        raise


def one_handler(value):
    try:
        return int(value)
    except ValueError:
        return 0


def nested(value):
    try:
        try:
            return int(value)
        except ValueError:
            return 0
    except Exception:
        return -1


class Ring(Spin):
    pass


class Spin(Ring):
    pass


def spinning(value):
    try:
        return int(value)
    except Ring:
        return 0


def a_parameter_named_like_a_builtin(LookupError, key, table):
    try:
        return table[key]
    except LookupError:
        return None
    except KeyError:
        return ""


def binds_a_name_with_except_as(path):
    try:
        return open(path, encoding="utf-8").read()
    except ValueError as ArithmeticError:
        return str(ArithmeticError)


def a_name_bound_by_except_as_elsewhere(a, b):
    try:
        return a / b
    except ArithmeticError:
        return 0
    except ZeroDivisionError:
        return -1


def UnicodeError():
    return "a function, not the builtin class"


def a_name_defined_by_def(text):
    try:
        return text.encode("ascii")
    except UnicodeError:
        return b""
    except UnicodeEncodeError:
        return None


ImportError = ModuleNotFoundError


def a_name_assigned_at_module_level(name):
    try:
        return __import__(name)
    except ImportError:
        return None
    except ModuleNotFoundError:
        return ""
