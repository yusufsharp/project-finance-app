#!/bin/sh
set -eu
# Внутри пода по умолчанию всё закрыто.
for chain in INPUT OUTPUT FORWARD; do
    iptables -P "$chain" DROP
    ip6tables -P "$chain" DROP
done
iptables -F
iptables -A INPUT -i lo -j ACCEPT
iptables -A OUTPUT -o lo -j ACCEPT
for chain in INPUT OUTPUT; do
    iptables -A "$chain" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
done

allow_in()  { iptables -A INPUT  -s "$1" -p tcp --dport "$2" -j ACCEPT; }
allow_out() { iptables -A OUTPUT -d "$1" -p tcp --dport "$2" -j ACCEPT; }

# API и worker
allow_in  10.72.3.40 9101  # Prometheus
allow_out 10.72.3.10 5672  # rabbit1
allow_out 10.72.3.11 5672  # rabbit2
allow_out 10.72.3.12 5672  # rabbit3

if [ "$1" = api ]; then
    allow_in  10.72.1.10 5000  # HAProxy
    allow_out 10.72.2.10 5432  # pg10
    allow_out 10.72.2.11 5432  # pg11
    allow_out 10.72.2.12 6379  # Redis
fi
exec su-exec nobody python -u "$1.py"
