"""Проверка снаружи, только через TLS. Один вызов = одно окно WAF."""
import json
import secrets
import ssl
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

folder = Path('output/lab')
tls = ssl.create_default_context(cafile=folder / 'tls/cert.pem')
passwords = dict(line.split('=', 1) for line in (folder / 'passwords').read_text().splitlines())
admin = dict(username='admin', password=passwords['ADMIN_PASSWORD'])


def call(method, path, status=200, data=None, cookie='', media='application/json'):
    headers = {'Content-Type': media, 'X-Kopilka': '1', 'Cookie': cookie}
    body = json.dumps(data).encode() if data else None
    req = Request('https://127.0.0.1:8080' + path, body, headers, method=method)
    try:
        response = urlopen(req, context=tls, timeout=20)
    except HTTPError as error:
        response = error
    with response:
        payload = response.read()
        h = response.headers
        print(method, path, response.code, h.get('X-Pod',''), h.get('X-Cache',''), h.get('X-WAF-Rule',''))
        assert response.code == status, (status, response.code, payload[:100], h.get('Retry-After'))
        if status >= 400:
            return h
        if path == '/auth/login':
            return h['Set-Cookie'].split(';')[0]
        return json.loads(payload)


if __name__ == '__main__':
    mode = sys.argv[1]
    if mode == 'waf':
        call('DELETE', '/api', 405)
        call('POST', '/operations', 415, {}, media='text/plain')
        for _ in range(8):
            assert call('GET', '/api')['message'] == 'Hello, world!'
        assert int(call('GET', '/api', 429)['Retry-After']) > 0
    elif mode == 'access':
        guest = dict(username='test' + secrets.token_hex(4), password=secrets.token_urlsafe(15))
        call('GET', '/operations', 401)
        sid = call('POST', '/auth/login', data=admin)
        user = call('POST', '/users', 201, dict(**guest, role='viewer'), sid)
        path = '/users/' + str(user['id'])
        visitor = call('POST', '/auth/login', data=guest)
        call('GET', '/operations', cookie=visitor)
        call('GET', '/users', 403, cookie=visitor)
        call('PUT', path, 200, {'role':'editor'}, sid)
        assert call('GET', '/auth/me', cookie=visitor)['role'] == 'editor'
        call('DELETE', path, cookie=sid)
        call('GET', '/operations', 401, cookie=visitor)
    elif mode == 'crud':
        sid = call('POST', '/auth/login', data=admin)
        data = dict(amount='5.25', category='Проверка', kind='expense')
        row = call('POST', '/operations', 201, data, sid)
        path = '/operations/' + str(row['id'])
        for _ in range(2):
            assert row in call('GET', '/operations', cookie=sid)['operations']
        updated = call('PUT', path, 200, dict(data, amount='6.00'), sid)
        assert updated in call('GET', '/operations', cookie=sid)['operations']
        call('DELETE', path, cookie=sid)
        assert updated not in call('GET', '/operations', cookie=sid)['operations']
        call('POST', '/auth/logout', cookie=sid)
        call('GET', '/operations', 401, cookie=sid)
    else:
        sys.exit('crud | access | waf')
