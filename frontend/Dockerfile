FROM nginx:1.28-alpine
ENV API_ORIGIN=http://operations:8080
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY index.html app.js styles.css /usr/share/nginx/html/
