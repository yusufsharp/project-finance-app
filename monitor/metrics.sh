run linux --network obs:ip=10.72.4.41 -v /proc:/host/proc:ro -v /sys:/host/sys:ro \
    docker.io/prom/node-exporter:v1.9.1 --path.procfs=/host/proc --path.sysfs=/host/sys
run nginx-metrics --network web:ip=10.72.1.41 docker.io/nginx/nginx-prometheus-exporter:1.4.2 \
    --nginx.scrape-uri=http://10.72.1.11:8081/status
run redis-metrics --network data:ip=10.72.2.41 docker.io/oliver006/redis_exporter:v1.74.0 \
    --redis.addr=redis://10.72.2.12:6379
for n in 10 11; do
    run pg$n-metrics --network data:ip=10.72.2.$((n+32)) \
        -e DATA_SOURCE_NAME="postgresql://finance:$DB_PASSWORD@10.72.2.$n:5432/finance?sslmode=disable" \
        docker.io/prometheuscommunity/postgres-exporter:v0.17.1
done
run prometheus --network obs:ip=10.72.4.40 --network web:ip=10.72.1.40 \
    --network data:ip=10.72.2.40 --network mq:ip=10.72.3.40 \
    -v "$PWD/monitor/prometheus.yml:/etc/prometheus/prometheus.yml:ro" -v metrics:/prometheus \
    docker.io/prom/prometheus:v3.5.0 --config.file=/etc/prometheus/prometheus.yml --storage.tsdb.retention.time=1d
run grafana --network obs:ip=10.72.4.30 -e GF_SECURITY_ADMIN_PASSWORD="$MON_PASSWORD" \
    -e GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=/dash/home.json -e GF_ANALYTICS_REPORTING_ENABLED=false \
    -v "$PWD/monitor/grafana/datasources:/etc/grafana/provisioning/datasources:ro" \
    -v "$PWD/monitor/grafana/dashboards:/etc/grafana/provisioning/dashboards:ro" -v "$PWD/monitor/home.json:/dash/home.json:ro" \
    docker.io/grafana/grafana:12.1.1
