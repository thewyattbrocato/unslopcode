import os
import subprocess
import time
import urllib.request

import requests


async def handler(path):
    time.sleep(1)  # hit
    data = open(path).read()  # hit
    requests.get("https://example.com", timeout=5)  # hit
    urllib.request.urlopen("https://example.com")  # hit
    subprocess.run(["ls"])  # hit
    subprocess.Popen(["ls"])  # hit
    os.waitpid(0, 0)  # hit
    return data
