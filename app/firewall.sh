#!/bin/sh
set -eu
iptables -F
iptables -P FORWARD DROP
iptables -A INPUT -i lo -j ACCEPT
iptables -A OUTPUT -o lo -j ACCEPT
for chain in INPUT OUTPUT; do
    iptables -A "$chain" -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
done
# Prometheus читает счётчики обоих типов процессов.
iptables -A INPUT -s 10.72.3.40 -p tcp --dport 9101 -j ACCEPT
iptables -A OUTPUT -d 10.72.3.8/29 -p tcp --dport 5672 -j ACCEPT
if [ "$1" = api ]; then
    iptables -A INPUT -s 10.72.1.10 -p tcp --dport 5000 -j ACCEPT
    iptables -A OUTPUT -d 10.72.2.10/31 -p tcp --dport 5432 -j ACCEPT
    iptables -A OUTPUT -d 10.72.2.12 -p tcp --dport 6379 -j ACCEPT
fi
iptables -A INPUT -j REJECT
iptables -A OUTPUT -j REJECT
ip6tables -P INPUT DROP
ip6tables -P OUTPUT DROP
exec su-exec nobody python -u "$1.py"
