import requests


def fetch(url, **extra):
    options = {"timeout": 5, **extra}
    return requests.get(url, **options)
