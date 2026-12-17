import json
import os
import re
import secrets
import threading
import time

import pika
import psycopg
import redis
from flask import Flask, g, jsonify, request
from prometheus_client import Counter, Histogram
from psycopg.rows import dict_row
from werkzeug.security import check_password_hash, generate_password_hash

import events

app = Flask(__name__)
cache = redis.Redis(host='10.72.2.12', socket_timeout=1, decode_responses=True)
requests = Counter('kopilka_requests', 'HTTP responses', ['code'])
requests.labels("200")
latency = Histogram('kopilka_seconds', 'Time spent on HTTP requests')
hits = Counter('kopilka_hits', 'Redis cache hits')
roles = {'viewer': ['read'], 'editor': ['read', 'write'],
         'admin': ['read', 'write', 'delete', 'users']}


def db():
    return psycopg.connect(host='10.72.2.10,10.72.2.11', target_session_attrs='read-write',
                           user='finance', dbname='finance', password=os.environ['DB_PASSWORD'],
                           connect_timeout=2, row_factory=dict_row)


def publish(channel):
    with db() as sql:
        for row in sql.execute('SELECT id FROM outbox LIMIT 20 FOR UPDATE SKIP LOCKED'):
            channel.basic_publish('', events.queue, str(row['id']).encode(),
                                  pika.BasicProperties(delivery_mode=2), mandatory=True)
            sql.execute('DELETE FROM outbox WHERE id=%s', (row['id'],))
            events.events.labels('sent').inc()


@app.before_request
def authorize():
    g.start = time.monotonic()
    if request.remote_addr != '10.72.1.10':
        return {'error': 'Только через HAProxy'}, 403
    if request.method in ('POST', 'PUT', 'DELETE') and request.headers.get('X-Kopilka') != '1':
        return {'error': 'Нет заголовка приложения'}, 403
    if request.method in ('POST', 'PUT') and request.endpoint != 'logout':
        if not isinstance(request.json, dict) or not all(isinstance(v, str) for v in request.json.values()):
            return {'error': 'Ожидаются текстовые поля'}, 400
    if request.endpoint in ('hello', 'login', None):
        return
    g.sid = 'session:' + request.cookies.get('sid', '')
    owner = cache.get(g.sid)
    with db() as sql:
        g.user = sql.execute('SELECT id,username,role FROM users WHERE id=%s', (owner,)).fetchone()
    if not g.user:
        return {'error': 'Войдите в систему'}, 401
    action = {'POST': 'write', 'PUT': 'write', 'DELETE': 'delete'}.get(request.method, 'read')
    if request.endpoint == 'users':
        action = 'users'
    if request.endpoint != 'logout' and action not in roles[g.user['role']]:
        return {'error': 'Недостаточно прав'}, 403


@app.after_request
def record(response):
    requests.labels(str(response.status_code)).inc()
    latency.observe(time.monotonic() - g.start)
    response.headers['X-Pod'] = os.environ['POD']
    return response


@app.errorhandler(redis.RedisError)
@app.errorhandler(psycopg.Error)
def unavailable(error):
    print('Storage error:', type(error).__name__)
    return {'error': 'Хранилище недоступно'}, 503


@app.get('/api')
def hello():
    return {'message': 'Hello, world!'}


@app.post('/auth/login')
def login():
    data = request.json
    with db() as sql:
        user = sql.execute('SELECT * FROM users WHERE username=%s', (data.get('username'),)).fetchone()
        if not user or not check_password_hash(user.pop('password_hash'), data.get('password', '')):
            return {'error': 'Проверьте логин и пароль'}, 401
        token = secrets.token_hex(32)
        cache.setex('session:' + token, 14400, user['id'])
    response = jsonify(user)
    response.set_cookie('sid', token, secure=True, httponly=True, samesite='Strict')
    return response


@app.post('/auth/logout')
def logout():
    cache.delete(g.sid)
    response = jsonify(ok=True)
    response.delete_cookie('sid', secure=True)
    return response


@app.get('/auth/me')
def me():
    return g.user


@app.route('/users', methods=['GET', 'POST'])
@app.route('/users/<int:uid>', methods=['PUT', 'DELETE'])
def users(uid=None):
    with db() as sql:
        if request.method == 'GET':
            return {'users': sql.execute('SELECT id,username,role FROM users ORDER BY id').fetchall()}
        if uid == g.user["id"] or uid == 1:
            return {'error': 'Нельзя менять свой аккаунт или исходного администратора'}, 403
        if request.method == 'DELETE':
            row = sql.execute('DELETE FROM users WHERE id=%s RETURNING id', (uid,)).fetchone()
            return {'deleted': uid} if row else ({'error': 'Нет пользователя'}, 404)
        data = request.json
        role = data.get('role')
        if role not in roles:
            return {'error': 'Неверная роль'}, 400
        if uid is not None:
            row = sql.execute('UPDATE users SET role=%s WHERE id=%s RETURNING id,username,role',
                              (role, uid)).fetchone()
            return row or ({'error': 'Нет пользователя'}, 404)
        name, password = data.get('username', ''), data.get('password', '')
        if not re.fullmatch(r'[\w.-]{3,32}', name) or not 12 <= len(password) <= 128:
            return {'error': 'Проверьте логин и пароль (12–128 символов)'}, 400
        row = sql.execute('''INSERT INTO users(username,password_hash,role) VALUES (%s,%s,%s)
                           ON CONFLICT DO NOTHING RETURNING id,username,role''',
                          (name, generate_password_hash(password), role)).fetchone()
        return (row, 201) if row else ({'error': 'Логин занят'}, 409)


@app.get('/operations')
def history():
    saved = cache.get('history')
    if saved:
        hits.inc()
        return {'operations': json.loads(saved)}, 200, {'X-Cache': 'HIT'}
    with db() as sql:
        rows = sql.execute('SELECT * FROM operations ORDER BY id DESC').fetchall()
    cache.setex('history', 15, app.json.dumps(rows))
    return {'operations': rows}, 200, {'X-Cache': 'MISS'}


@app.post('/operations')
@app.route('/operations/<int:uid>', methods=['PUT', 'DELETE'])
def change(uid=None):
    with db() as sql:
        if request.method == 'DELETE':
            row = sql.execute('DELETE FROM operations WHERE id=%s RETURNING id', (uid,)).fetchone()
        else:
            data = request.json
            amount, category, kind = str(data.get('amount')), data.get('category', '').strip(), data.get('kind')
            if not (re.fullmatch(r'[0-9]{1,10}(\.[0-9]{1,2})?', amount) and amount.strip('0.')
                    and 1 <= len(category) <= 100 and kind in ('income', 'expense')):
                return {'error': 'Проверьте сумму, категорию и тип'}, 400
            values = (amount, category, kind)
            if uid is None:
                row = sql.execute('INSERT INTO operations(amount,category,kind) VALUES (%s,%s,%s) RETURNING *',
                                  values).fetchone()
                sql.execute('INSERT INTO outbox VALUES (%s)', (row['id'],))
            else:
                row = sql.execute('UPDATE operations SET amount=%s,category=%s,kind=%s WHERE id=%s RETURNING *',
                                  (*values, uid)).fetchone()
        if not row:
            return {'error': 'Операция не найдена'}, 404
    try:
        cache.delete('history')
    except redis.RedisError:
        print('Кэш истечёт через 15 секунд')
    return row, 201 if uid is None else 200


if __name__ == '__main__':
    with db() as sql:
        sql.execute("INSERT INTO users(username,password_hash,role) VALUES ('admin',%s,'admin') ON CONFLICT DO NOTHING",
                    (generate_password_hash(os.environ['ADMIN_PASSWORD']),))
    threading.Thread(target=events.listen, args=(publish,), daemon=True).start()
    app.run(host='0.0.0.0', port=5000)
