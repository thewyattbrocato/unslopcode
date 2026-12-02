import httpx
import requests


def fetch(url, session):
    requests.get(url, timeout=10)
    requests.post(url, json={}, timeout=(3.05, 27))
    httpx.get(url)
    httpx.get(url, timeout=5.0)
    return session.get(url)
