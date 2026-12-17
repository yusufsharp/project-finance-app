import json
import ssl
from base64 import b64encode
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

path = Path('output/lab')
tls = ssl.create_default_context(cafile=path / 'tls/cert.pem')
password = dict(line.split('=', 1) for line in (path / 'passwords').read_text().splitlines())['MON_PASSWORD']
auth = 'Basic ' + b64encode(('admin:' + password).encode()).decode()


def get(port, endpoint):
    req = Request(f'https://127.0.0.1:{port}/api/{endpoint}', headers={'Authorization': auth})
    with urlopen(req, context=tls, timeout=15) as result:
        return json.load(result)


targets = get(9090, 'v1/targets')['data']['activeTargets']
for t in targets:
    print(t['labels']['service'], t['labels']['instance'], t['health'], t['lastError'])
assert len(targets) >= 17 and all(t['health'] == 'up' for t in targets)
for metric in ['pg_up','nginx_up','redis_up','node_memory_MemTotal_bytes','kopilka_requests_total',
               'kopilka_seconds_count','kopilka_hits_total','rabbitmq_build_info','haproxy_server_status{state="UP"}']:
    results = get(9090, 'v1/query?query=' + quote(metric))['data']['result']
    values = [float(r['value'][1]) for r in results]
    print(metric, values[:8])
    assert results and (not (metric.endswith('_up') or metric.startswith('haproxy')) or min(values) == 1)
dashboard = get(3000, 'dashboards/uid/kopilka')['dashboard']
print(dashboard['title'], len(dashboard['panels']))
assert get(3000, 'datasources/uid/prom/health')['status'] == 'OK'
