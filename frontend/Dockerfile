FROM python:3.13-alpine AS pages
WORKDIR /pages
COPY build.py index.html app.js styles.css architecture.html nginx.conf ./
RUN python build.py

FROM nginx:1.28-alpine
ENV API_ORIGIN=http://operations:8080 CLIENT_CIDR=172.29.10.1/32 NGINX_ENVSUBST_OUTPUT_DIR=/tmp
# Compose runs as the owner of the read-only TLS mount. The kind gateway
# uses a root-owned Secret. Both can write the PID and rendered config here.
RUN sed -i -e '1i load_module modules/ngx_http_js_module.so;' \
    -e 's/worker_processes  auto;/worker_processes  2;/' \
    -e 's@/run/nginx.pid@/tmp/nginx.pid@' \
    -e 's@/etc/nginx/conf.d/\*.conf@/tmp/default.conf@' /etc/nginx/nginx.conf \
    && mkdir -p /usr/share/nginx/html/health && printf ok > /usr/share/nginx/html/health/frontend
COPY waf.js /etc/nginx/waf.js
COPY --from=pages /pages/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=pages /pages/index.html /pages/app.js /pages/styles.css /pages/architecture.html /usr/share/nginx/html/
