#!/bin/sh
# A readable pg_dump inventory alone may describe an empty pre-migration DB.
set -eu
contents=$(pg_restore --list "$1")

has_entry() {
    printf '%s\n' "$contents" | grep -Eq "^[0-9]+; [0-9]+ [0-9]+ $1 public $2 "
}

tables='operations outbox'
# Archives from HW5–6 predate both account tables. New backups require both.
if [ "${2:-}" != --allow-legacy ] || has_entry TABLE '(app_users|app_sessions|pending_cache_deletes)'; then
    tables="$tables app_users app_sessions"
fi
if [ "${2:-}" != --allow-legacy ] || has_entry TABLE pending_cache_deletes; then
    tables="$tables pending_cache_deletes"
fi

for table in $tables; do
    if ! has_entry TABLE "$table"; then
        echo "Archive has no public.$table table. Create a backup after the API is ready." >&2
        exit 1
    fi
    if [ "$table" = app_sessions ]; then
        if has_entry 'TABLE DATA' app_sessions; then
            echo 'Archive must not contain session data' >&2
            exit 1
        fi
    elif ! has_entry 'TABLE DATA' "$table"; then
        echo "Archive has no data section for public.$table" >&2
        exit 1
    fi
done
