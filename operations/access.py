"""Access checks for the shared ledger. Only the CLI can bootstrap the first admin."""
import hashlib
import hmac
from http.cookies import CookieError, SimpleCookie
import ipaddress
import json
import os
import re
import secrets
import uuid

import psycopg

PEERS = [ipaddress.ip_network(cidr) for cidr in os.environ.get(
    "API_ALLOWED_PEERS", "127.0.0.1/32").split(",")]
ROLES = {
    "viewer": ["read"],
    "editor": ["read", "write"],
    "admin": ["read", "write", "delete", "users"],
}
COOKIE = "__Host-kopilka"
SESSION_SECONDS = 8 * 3600
ROUNDS = 600_000
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,31}")


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), ROUNDS)
    return f"pbkdf2_sha256${ROUNDS}${salt}${digest.hex()}"


def bootstrap(conn, password):
    if len(password) < 12:
        raise ValueError("Invalid bootstrap password")
    conn.execute("INSERT INTO app_users (id, username, password_hash, role) "
                 "VALUES (%s, 'admin', %s, 'admin') ON CONFLICT (username) DO NOTHING",
                 (uuid.uuid4(), password_hash(password)))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def cookie(token):
    expiry = SESSION_SECONDS if token else 0
    return f"{COOKIE}={token}; Path=/; Max-Age={expiry}; Secure; HttpOnly; SameSite=Strict"


class AccessError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def user_info(row):
    return {"id": str(row["id"]), "username": row["username"], "role": row["role"],
            "permissions": ROLES[row["role"]]}


class Access:
    def __init__(self, handler, database):
        self.http = handler
        self.database = database
        self.path = handler.path
        self.method = handler.command

    def body(self):
        try:
            length = int(self.http.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384 or self.http.headers.get_content_type() != "application/json":
                raise ValueError()
            data = json.loads(self.http.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (ValueError, RecursionError):
            raise AccessError(400, "Ожидается объект JSON.")

    def credentials(self, data):
        name, password = data.get("username"), data.get("password")
        if not isinstance(name, str) or not USERNAME.fullmatch(name.strip().lower()):
            raise AccessError(400, "Логин от 3 до 32 символов. Используйте латинские буквы и цифры.")
        if not isinstance(password, str) or not 1 <= len(password) <= 128:
            raise AccessError(400, "Укажите пароль длиной до 128 символов.")
        return name.strip().lower(), password

    def session_key(self):
        jar = SimpleCookie()
        try:
            jar.load(self.http.headers.get("Cookie", ""))
        except CookieError:
            return None
        token = jar.get(COOKIE)
        if token and re.fullmatch(r"[a-f0-9]{64}", token.value):
            return token_hash(token.value)
        return None

    def login(self):
        name, password = self.credentials(self.body())
        with self.database() as conn:
            row = conn.execute("SELECT id, username, role, password_hash FROM app_users "
                               "WHERE username=%s", (name,)).fetchone()
        stored = row["password_hash"] if row else f"pbkdf2_sha256${ROUNDS}${'0'*32}${'0'*64}"
        if not hmac.compare_digest(stored, password_hash(password, stored.split("$")[2])) or not row:
            raise AccessError(401, "Неверный логин или пароль.")
        token = secrets.token_hex(32)
        with self.database() as conn:
            current = conn.execute("SELECT id, username, role FROM app_users WHERE id=%s "
                                   "AND password_hash=%s FOR SHARE", (row["id"], stored)).fetchone()
            if not current:
                raise AccessError(401, "Войдите снова.")
            conn.execute("DELETE FROM app_sessions WHERE expires_at <= now() OR token_hash=%s",
                         (self.session_key(),))
            conn.execute("INSERT INTO app_sessions VALUES (%s, %s, now() + %s * interval '1 second')",
                         (token_hash(token), row["id"], SESSION_SECONDS))
        self.http.respond(200, user_info(current), set_cookie=cookie(token))

    def identity(self):
        key = self.session_key()
        if key:
            with self.database() as conn:
                row = conn.execute("SELECT u.id, u.username, u.role FROM app_users u JOIN app_sessions s "
                                   "ON s.user_id=u.id WHERE s.token_hash=%s AND s.expires_at>now()",
                                   (key,)).fetchone()
            if row:
                return user_info(row)
        raise AccessError(401, "Войдите в Копилку.")

    def users(self, actor):
        if self.path == "/users" and self.method == "GET":
            with self.database() as conn:
                rows = conn.execute("SELECT id, username, role FROM app_users ORDER BY username").fetchall()
            self.http.respond(200, {"users": [user_info(row) for row in rows], "roles": ROLES})
            return
        if self.path == "/users" and self.method == "POST":
            data = self.body()
            name, password = self.credentials(data)
            role = data.get("role")
            if not isinstance(role, str) or role not in ROLES or not 12 <= len(password) <= 128:
                raise AccessError(400, "Укажите роль и пароль от 12 до 128 символов.")
            digest = password_hash(password)
            with self.database() as conn:
                row = conn.execute("INSERT INTO app_users (id,username,password_hash,role) "
                                   "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id,username,role",
                                   (uuid.uuid4(), name, digest, role)).fetchone()
            if not row:
                raise AccessError(409, "Логин уже занят.")
            self.http.respond(201, user_info(row))
            return
        match = re.fullmatch(r"/users/([0-9a-f-]{36})", self.path)
        if not match or self.method not in ("PUT", "DELETE"):
            raise AccessError(404, "Страница не найдена.")
        try:
            target = uuid.UUID(match[1])
        except ValueError:
            raise AccessError(400, "Неверный идентификатор.")
        if str(target) == actor["id"]:
            raise AccessError(409, "Нельзя менять собственную роль или удалять себя.")
        role = self.body().get("role") if self.method == "PUT" else None
        if self.method == "PUT" and (not isinstance(role, str) or role not in ROLES):
            raise AccessError(400, "Неизвестная роль.")
        with self.database() as conn:
            current = conn.execute("SELECT username FROM app_users WHERE id=%s FOR UPDATE",
                                   (target,)).fetchone()
            if not current:
                raise AccessError(404, "Пользователь не найден.")
            if current["username"] == "admin":
                raise AccessError(409, "Основная учётная запись защищена.")
            if self.method == "DELETE":
                conn.execute("DELETE FROM app_users WHERE id=%s", (target,))
                result = {"deleted": str(target)}
            else:
                row = conn.execute("UPDATE app_users SET role=%s WHERE id=%s RETURNING id, username, role",
                                   (role, target)).fetchone()
                conn.execute("DELETE FROM app_sessions WHERE user_id=%s", (target,))
                result = user_info(row)
        self.http.respond(200, result)

    def dispatch(self, operation):
        try:
            peer = ipaddress.ip_address(self.http.client_address[0])
            if not any(peer in net for net in PEERS):
                raise AccessError(403, "Источник запроса запрещён.")
            if self.method == "GET" and self.path in ("/", "/health/ready"):
                return operation()
            if self.method != "GET" and (
                self.http.headers.get("X-Kopilka") != "1" or
                self.http.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none")
            ):
                raise AccessError(403, "Запрос отклонён. Обновите страницу.")
            if self.path == "/auth/login" and self.method == "POST":
                return self.login()
            if self.path == "/auth/logout" and self.method == "POST":
                with self.database() as conn:
                    conn.execute("DELETE FROM app_sessions WHERE token_hash=%s", (self.session_key(),))
                return self.http.respond(200, {"ok": True}, set_cookie=cookie(""))
            actor = self.identity()
            if self.path == "/auth/me" and self.method == "GET":
                return self.http.respond(200, actor)
            if self.path == "/users" or self.path.startswith("/users/"):
                if "users" not in actor["permissions"]:
                    raise AccessError(403, "Управлять пользователями может только администратор.")
                return self.users(actor)
            if self.path != "/operations" and not self.path.startswith("/operations/"):
                raise AccessError(404, "Страница не найдена.")
            action = {"GET": "read", "POST": "write", "PUT": "write", "DELETE": "delete"}
            if action.get(self.method) not in actor["permissions"]:
                raise AccessError(403, "У вашей роли нет прав на это действие.")
            operation()
        except AccessError as error:
            self.http.respond(error.status, {"error": str(error)})
        except psycopg.Error:
            self.http.respond(503, {"error": "База данных временно недоступна."})
