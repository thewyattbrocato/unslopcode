import httpx
import requests


def fetch(url):
    requests.get(url)  # hit
    requests.post(url, json={})  # hit
    requests.get(url, timeout=None)  # hit
    httpx.get(url, timeout=None)  # hit
    return requests.request("GET", url)  # hit
