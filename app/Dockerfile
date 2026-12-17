FROM docker.io/library/python:3.13-alpine
RUN apk add --no-cache iptables su-exec && pip install --no-cache-dir \
    Flask==3.1.2 'psycopg[binary]==3.2.13' redis==6.4.0 pika==1.3.2 prometheus-client==0.23.1
WORKDIR /app
COPY . .
ENTRYPOINT ["sh", "firewall.sh"]
CMD ["api"]
