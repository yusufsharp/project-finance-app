from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from urllib.request import urlopen


def hello(_):
    with urlopen('http://10.72.1.10:8080/api', timeout=5) as response:
        pod = response.headers['X-Pod']
        assert pod == response.headers['X-Backend'] and b'Hello' in response.read()
        return pod


start = monotonic()
with ThreadPoolExecutor(8) as pool:
    counts = Counter(pool.map(hello, range(500)))
print(counts, round(500 / (monotonic() - start)), 'req/s')
assert len(counts) == 2
