"""Handlers that can never run, because an earlier handler already catches them."""
import json


class StoreError(Exception):
    pass


class MissingKey(StoreError):
    pass


class Gone(MissingKey):
    pass


def parse(text):
    try:
        return json.loads(text)
    except Exception:
        return None
    except ValueError:  # hit
        return {}


def lookup(table, key):
    try:
        return table[key]
    except LookupError:
        return None
    except (KeyError, IndexError):  # hit
        return None


def read(path):
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return ""
    except FileNotFoundError:  # hit
        return None
    except PermissionError:  # hit
        return None


def fetch(store, key):
    try:
        return store.get(key)
    except StoreError:
        raise
    except MissingKey:  # hit
        return None


def mixed(value):
    try:
        return int(value)
    except Exception:
        return 0
    except (ValueError, TypeError):  # hit
        return -1


def fetch_deep(store, key):
    try:
        return store.get(key)
    except StoreError:
        raise
    except Gone:  # hit
        return None


def after_an_unknown_handler(text):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {}
    except Exception:
        return None
    except ValueError:  # hit
        return []
