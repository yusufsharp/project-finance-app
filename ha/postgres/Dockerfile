FROM docker.io/library/postgres:16-alpine
RUN apk add --no-cache python3 py3-pip \
    && pip3 install --break-system-packages --no-cache-dir 'patroni[etcd3,psycopg3]==4.1.0' 'psycopg[binary]==3.2.13' \
    && mkdir -p /var/lib/postgresql/patroni \
    && chown postgres:postgres /var/lib/postgresql/patroni
COPY patroni.yml /etc/patroni.yml
COPY bootstrap-db.sh /usr/local/bin/
RUN chmod 755 /usr/local/bin/bootstrap-db.sh
USER postgres
ENV PATRONI_SUPERUSER_USERNAME=finance PATRONI_REPLICATION_USERNAME=replicator PATRONI_REWIND_USERNAME=finance
ENTRYPOINT ["patroni", "/etc/patroni.yml"]
