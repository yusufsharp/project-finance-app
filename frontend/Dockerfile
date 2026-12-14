FROM nginx:1.28-alpine
ENV API_ORIGIN=http://operations:8080 PROBE_IP=127.0.0.1 CLIENT_CIDR=172.29.10.1/32
RUN mkdir -p /usr/share/nginx/html/health && printf ok > /usr/share/nginx/html/health/frontend
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY index.html app.js styles.css /usr/share/nginx/html/
