#!/bin/bash
set -eu
for container in api21 api22 worker; do
    echo "$container"
    ./p exec "$container" iptables -S
    ./p exec "$container" ip6tables -S
done
./p exec api21 nc -z -w2 10.72.2.10 5432
if ./p exec worker nc -z -w2 10.72.2.10 5432; then exit 1; fi
echo 'API → PostgreSQL разрешено, worker → PostgreSQL запрещено'
# В одной сети mq доступны сообщения, но не метрики брокера.
./p exec worker nc -z -w2 10.72.3.10 5672
if ./p exec worker nc -z -w2 10.72.3.10 15692; then exit 1; fi
echo 'worker → rabbit1:5672 разрешено, порт 15692 запрещён'
code=$(./p run --rm --network web --entrypoint python localhost/kapp -c '
import http.client, ssl
c = http.client.HTTPSConnection("10.72.1.11",context=ssl._create_unverified_context())
c.request("GET","/api")
print(c.getresponse().status)')
echo "Другой IP → $code"
test "$code" = 403

db_rule() {
    for api in api21 api22; do
        ./p exec "$api" iptables "$1" OUTPUT -p tcp --dport 5432 -j REJECT
    done
}
login() {
    PYTHONPATH=check python3 -c "from web import call,admin; call('POST','/auth/login',$1,admin)"
}
login 200
trap 'db_rule -D' EXIT
db_rule -I
login 503
db_rule -D
trap - EXIT
login 200
