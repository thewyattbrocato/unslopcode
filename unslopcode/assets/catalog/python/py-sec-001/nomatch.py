# Agent-written fixture.
import json

import yaml


def load_cache(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def load_settings(text):
    return yaml.safe_load(text)


def load_settings_explicit(text):
    return yaml.load(text, Loader=yaml.SafeLoader)
