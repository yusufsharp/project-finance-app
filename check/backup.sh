#!/bin/bash
set -eu
leader=$(./lab primary)
file=output/lab/finance-$(date +%Y%m%d-%H%M%S).dump
copy=copy_$$
umask 077
./p exec "$leader" pg_dump -U finance -Fc finance > "$file"
./p exec "$leader" createdb -U finance "$copy"
trap './p exec "$leader" dropdb -U finance "$copy"' EXIT
./p exec -i "$leader" pg_restore -U finance -e -d "$copy" < "$file"
for name in finance "$copy"; do
    ./p exec "$leader" psql -U finance -d "$name" -Atc \
        'SELECT count(*),md5(json_agg(operations ORDER BY id)::text) FROM operations' > "output/lab/$name.sum"
done
cmp "output/lab/$copy.sum" output/lab/finance.sum
echo "Восстановлено из $file. Число операций и отпечаток совпадают:"
cat output/lab/finance.sum
