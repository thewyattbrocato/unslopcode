# Agent-written fixture.
import marshal
import pickle

import yaml


def load_cache(path):
    with open(path, "rb") as handle:
        return pickle.load(handle)  # hit


def load_message(data):
    return pickle.loads(data)  # hit


def load_settings(text):
    return yaml.load(text, Loader=yaml.Loader)  # hit


def load_code(data):
    return marshal.loads(data)  # hit
