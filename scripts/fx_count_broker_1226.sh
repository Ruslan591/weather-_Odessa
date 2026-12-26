IPS=$(getent ahostsv4 api.stockstrader.com | awk '{print $1}' | sort -u)
F=$(for i in $IPS; do printf 'dst host %s or ' $i; done); F="(${F% or }) and tcp[tcpflags] & (tcp-syn|tcp-ack) == tcp-syn"
timeout 150 tcpdump -nn -i any -l "$F" 2>/dev/null | wc -l
