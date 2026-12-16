// Positive security model for the Kopilka HTTP contract. Runs inside NGINX,
// before either the static handler or proxy_pass. No client-supplied IP headers.
const LIMIT = 10;
const WINDOW_MS = 60000;

function methods(path) {
    if (path === '/auth/login' || path === '/auth/logout') return ['POST'];
    if (path === '/operations' || path === '/users') return ['GET', 'POST'];
    if (/^\/operations\/[^/]+$/.test(path)) return ['GET', 'PUT', 'DELETE'];
    if (/^\/users\/[^/]+$/.test(path)) return ['PUT', 'DELETE'];
    if (path === '/auth/me' || path === '/api' || path === '/health/ready') return ['GET'];
    return ['GET', 'HEAD'];
}

// Each accepted request claims one of ten independent keys for exactly 60 s.
// SharedDict.add is insert-if-absent across workers. Competing requests cannot
// both use the same free slot. A refusal never extends the current window.
function retryAfter(ip, slots, now) {
    let earliest = now + WINDOW_MS;
    for (let i = 0; i < LIMIT; i++) {
        const key = ip + ':' + i;
        if (slots.add(key, now)) return 0;
        const stamp = slots.get(key);
        earliest = Math.min(earliest, stamp === undefined ? now : stamp + WINDOW_MS);
    }
    return Math.max(1, Math.ceil((earliest - now) / 1000));
}

function check(r) {
    if (r.variables.allowed_peer !== '1') return '';
    // Only the container's own readiness check. External GETs to this path count.
    if (r.remoteAddress === '127.0.0.1' && r.method === 'GET' && r.uri === '/health/frontend') return '';
    try {
        const wait = retryAfter(r.remoteAddress, ngx.shared.ip_slots, Date.now());
        if (wait) {
            r.variables.retry_after = String(wait);
            return 'ip-window';
        }
    } catch (e) {
        r.error('WAF slot allocation failed: ' + e);
        return 'unavailable';
    }

    const allowed = methods(r.uri);
    if (allowed.indexOf(r.method) < 0) {
        r.variables.allowed_methods = allowed.join(', ');
        return 'method';
    }
    // Logout has no payload. Accept the UTF-8 parameter emitted by JSON clients.
    if ((r.method === 'PUT' || r.method === 'POST') && r.uri !== '/auth/logout') {
        const media = r.headersIn['Content-Type'] || '';
        if (!/^application\/json(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?\s*$/i.test(media)) return 'json';
    }
    return '';
}

export default {check};
