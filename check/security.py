"""Ищем реальные события каждого компонента в трёх индексах."""
import json
import subprocess
from pathlib import Path

directory = Path('output/lab')
password = dict(line.split('=', 1) for line in (directory / 'passwords').read_text().splitlines())['MON_PASSWORD']
names = {log.stem for log in (directory / 'logs').glob('*.log')}


def search(host, index, field):
    terms = names | {'ALERT', 'WARNING'}
    filters = {term: {'match_phrase': {field: ('level ' if term.isupper() else 'component ') + term}}
               for term in terms}
    if host == 'elastic':
        filters = {term: {'term': {('level' if term.isupper() else 'component') + '.keyword': term}}
                   for term in terms}
    query = {'size': 0, 'aggs': {'found': {'filters': {'filters': filters}}}}
    result = subprocess.check_output(['./p','exec',host,'curl','-fsS',f'localhost:9200/{index}/_search',
                                      '-H','Content-Type: application/json','-d',json.dumps(query)])
    buckets = json.loads(result)['aggregations']['found']['buckets']
    return {name for name, bucket in buckets.items() if bucket['doc_count']}


result = subprocess.check_output(['./p','exec','splunk','curl','-kfsS','-u','admin:' + password,
    'https://localhost:8089/services/search/jobs/export', '-d','output_mode=json','--data-urlencode',
    'search=search index=main | spath | stats values(component) AS names values(level) AS levels'])
splunk = json.loads(result.splitlines()[-1])['result']
sources = {'Splunk': set(splunk['names']) | set(splunk.get('levels', [])),
           'Graylog': search('opensearch', 'graylog_*', 'message'),
           'ELK': search('elastic', 'kopilka-logs', 'message')}
for system, found in sources.items():
    missing = (names | {'ALERT', 'WARNING'}) - found
    print(system, len(names & found), 'из', len(names), 'отсутствуют:', sorted(missing))
assert len(names) >= 26 and all(names | {'ALERT', 'WARNING'} <= found for found in sources.values())
