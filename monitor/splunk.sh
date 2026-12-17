#!/bin/sh
set -eu
cd /opt/splunk
if [ ! -f etc/system/local/inputs.conf ]; then
    cp -a /opt/splunk-etc/. etc/
    umask 077
    printf '[user_info]\nUSERNAME = admin\nPASSWORD = %s\n' "$SPLUNK_PASSWORD" >etc/system/local/user-seed.conf
    printf '[udp://5555]\nsourcetype = _json\nindex = main\n' >etc/system/local/inputs.conf
fi
exec bin/splunk start --accept-license --answer-yes --no-prompt --nodaemon
