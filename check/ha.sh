#!/bin/bash
set -eu
leader=$(./lab primary)
replica=pg10
[[ $leader == pg10 ]] && replica=pg11
sql() { ./p exec "$1" psql -U finance -d finance -Atc "$2"; }
test "$(sql "$leader" "SELECT count(*) FROM pg_stat_replication WHERE sync_state='sync'")" = 1
rows=$(sql "$leader" 'SELECT count(*) FROM operations')
echo "PostgreSQL: $leader, строк $rows"
trap './p start "$leader"' EXIT
SECONDS=0
./p kill "$leader"
for i in {1..60}; do
    if [[ $(./lab primary || true) == "$replica" ]]; then break; fi
    sleep 1
done
test "$(./lab primary)" = "$replica"
test "$(sql "$replica" 'SELECT count(*) FROM operations')" = "$rows"
echo "Теперь $replica, прошло $SECONDS с"
./p start "$leader"
trap - EXIT

queue() {
    ./p exec "$1" rabbitmqctl -q list_queues name leader online
}
before=$(queue rabbit2)
echo "$before"
leader=$(echo "$before" | awk '/^operation.created/{split($2,a,"@"); print a[2]}')
[[ "$leader" =~ ^rabbit[123]$ ]]
peer=rabbit2
[[ $leader == rabbit2 ]] && peer=rabbit1
trap './p start "$leader"' EXIT
SECONDS=0
./p kill "$leader"
for i in {1..20}; do
    after=$(queue "$peer")
    if echo "$after" | grep -q 'operation.created.*rabbit@' && ! echo "$after" | grep -q "@$leader"; then break; fi
    sleep 1
done
echo "$after"
echo "$after" | grep -q 'operation.created.*rabbit@'
! echo "$after" | grep -q "@$leader" || exit 1
echo "Смена лидера очереди за $SECONDS с"
python3 check/web.py crud
id=$(sql "$replica" 'SELECT last_value FROM operations_id_seq')
sleep 7
./p logs --since 30s worker 2>&1 | grep "operation.created $id$"
./p start "$leader"
trap - EXIT
