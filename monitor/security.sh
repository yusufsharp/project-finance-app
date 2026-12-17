# Общий сборщик Logstash читает локальные журналы и отправляет их в три системы.
case "$1" in
    elk)
        mkdir -p "$dir/alerts"
        run elastic --network obs:ip=10.72.4.50 -e discovery.type=single-node \
            -e xpack.security.enabled=false -e xpack.ml.enabled=false -e ingest.geoip.downloader.enabled=false \
            -e ES_JAVA_OPTS='-Xms512m -Xmx512m -XX:ActiveProcessorCount=2' \
            -v search:/usr/share/elasticsearch/data docker.io/elastic/elasticsearch:8.17.4
        wait_for ./p exec elastic curl -fsS localhost:9200
        run kibana --network obs:ip=10.72.4.56 -e ELASTICSEARCH_HOSTS=http://10.72.4.50:9200 \
            -e TELEMETRY_ENABLED=false -e XPACK_FLEET_ENABLED=false docker.io/elastic/kibana:8.17.4
        run logstash --network obs:ip=10.72.4.51 --user 0 \
            -e LS_JAVA_OPTS='-Xms256m -Xmx384m -XX:ActiveProcessorCount=2' \
            -e XPACK_MONITORING_ENABLED=false -v "$dir/logs:/logs:ro" -v "$dir/alerts:/alerts" \
            -v "$PWD/monitor/logstash.conf:/usr/share/logstash/pipeline/logstash.conf:ro" \
            docker.io/elastic/logstash:8.17.4
        url=https://127.0.0.1:5601/api
        wait_for curl --cacert "$dir/tls/cert.pem" -fsS "$url/status"
        curl --cacert "$dir/tls/cert.pem" -fsS -H 'kbn-xsrf: yes' -H 'Content-Type: application/json' \
            -d '{"override":true,"data_view":{"id":"kopilka","title":"kopilka-*","timeFieldName":"@timestamp"}}' "$url/data_views/data_view" >/dev/null
        ;;
    graylog)
        run mongo --network obs:ip=10.72.4.91 docker.io/library/mongo:7.0 --wiredTigerCacheSizeGB 0.25
        run opensearch --network obs:ip=10.72.4.92 -e discovery.type=single-node \
            -e DISABLE_SECURITY_PLUGIN=true -e DISABLE_INSTALL_DEMO_CONFIG=true \
            -e OPENSEARCH_JAVA_OPTS='-Xms512m -Xmx512m -XX:ActiveProcessorCount=2' \
            docker.io/opensearchproject/opensearch:2.19.2
        run graylog --network obs:ip=10.72.4.90 -e GRAYLOG_PASSWORD_SECRET="$MON_PASSWORD$COOKIE" \
            -e GRAYLOG_ROOT_PASSWORD_SHA2="$(printf %s "$MON_PASSWORD" | sha256sum | cut -d' ' -f1)" \
            -e GRAYLOG_PROMETHEUS_EXPORTER_ENABLED=true -e GRAYLOG_PROMETHEUS_EXPORTER_BIND_ADDRESS=0.0.0.0:9833 \
            -e GRAYLOG_HTTP_EXTERNAL_URI=https://127.0.0.1:9000/ \
            -e GRAYLOG_MONGODB_URI=mongodb://10.72.4.91:27017/graylog \
            -e GRAYLOG_ELASTICSEARCH_HOSTS=http://10.72.4.92:9200 \
            -e GRAYLOG_SERVER_JAVA_OPTS='-Xms384m -Xmx512m -XX:ActiveProcessorCount=2' docker.io/graylog/graylog:6.3
        url=https://127.0.0.1:9000/api/system/inputs
        wait_for curl --cacert "$dir/tls/cert.pem" -fsS -u "admin:$MON_PASSWORD" "$url"
        if curl --cacert "$dir/tls/cert.pem" -fsS -u "admin:$MON_PASSWORD" "$url" | grep -q Kopilka; then return; fi
        curl --cacert "$dir/tls/cert.pem" -fsS -u "admin:$MON_PASSWORD" -H 'X-Requested-By: lab' \
            -H 'Content-Type: application/json' -d '{"title":"Kopilka","global":true,
            "type":"org.graylog2.inputs.raw.udp.RawUDPInput",
            "configuration":{"bind_address":"0.0.0.0","port":5555,"recv_buffer_size":262144,"number_worker_threads":2}}' "$url"
        ;;
    splunk)
        ./p container exists splunk || [[ ${ACCEPT_SPLUNK:-} == yes ]] || { echo 'Прочитайте условия Splunk в README'; exit 1; }
        run splunk --network obs:ip=10.72.4.80 -e SPLUNK_PASSWORD="$MON_PASSWORD" \
            -e SPLUNK_START_ARGS=--accept-license -e SPLUNK_GENERAL_TERMS=--accept-sgt-current-at-splunk-com \
            --user splunk --entrypoint sh --no-healthcheck -v "$PWD/monitor/splunk.sh:/start:ro" \
            -v splunk-etc:/opt/splunk/etc -v splunk-var:/opt/splunk/var docker.io/splunk/splunk:10.0.2 /start
        wait_for ./p exec splunk curl -kfsS -u "admin:$MON_PASSWORD" https://localhost:8089/services/server/info
        ;;
esac
