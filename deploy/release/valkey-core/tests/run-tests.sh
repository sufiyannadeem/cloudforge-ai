#!/bin/sh
# Runs INSIDE the isolated launcher container (no network, uid 1000, read-only /inputs). Prints PASS/FAIL lines.
export LD_LIBRARY_PATH=/inputs/rootfs/usr/lib:/inputs/rootfs/lib
export VKLOAD="/inputs/rootfs/lib/ld-musl-x86_64.so.1 --library-path /inputs/rootfs/usr/lib:/inputs/rootfs/lib"
export TESTPW="T3st-Passw0rd-$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
C=/inputs/certs; CLI="$VKLOAD /inputs/rootfs/usr/bin/valkey-cli"; fails=0
ok(){ echo "PASS $1"; }; bad(){ echo "FAIL $1"; fails=$((fails+1)); }
t(){ n=$1; shift; if "$@" >/work/o 2>&1; then ok "$n"; else bad "$n"; fi; }
cli(){ cert=$1; key=$2; ca=$3; shift 3; REDISCLI_AUTH="${PW-$TESTPW}" timeout 8 $CLI --tls --cacert $ca --cert $cert --key $key -h 127.0.0.1 -p 6380 "$@"; }
good(){ cli $C/client-server.crt $C/client-server.key $C/ca.crt "$@"; }
has(){ grep -q -- "$1" /work/o; }
hasi(){ grep -qi -- "$1" /work/o; }
$VKLOAD /inputs/rootfs/usr/bin/valkey-server --version | grep -q 'v=9.0.8' && ok version-9.0.8 || bad version-9.0.8
sh /inputs/start-server.sh >/work/server.log 2>&1 &
i=0; while [ $i -lt 40 ]; do sh /inputs/probe.sh >/dev/null 2>&1 && break; i=$((i+1)); sleep 0.5; done
export REDISCLI_AUTH="$TESTPW"; sh /inputs/probe.sh && ok probe-secure-ping-PONG || bad probe-secure-ping-PONG
good INFO modules >/work/o 2>&1; [ "$(grep -c '^module:name=' /work/o)" = 1 ] && has '^module:name=tls,' && ok modules-tls-only || bad modules-tls-only
good MODULE LIST >/work/o 2>&1; [ "$(grep -c '^name$' /work/o)" = 1 ] && has '^tls$' && ok module-list-tls-only || bad module-list-tls-only
good MODULE LOAD /work/evil.so >/work/o 2>&1; hasi 'unknown command\|not allowed\|disabled\|ERR' && ok module-load-refused || bad module-load-refused
good DEBUG SLEEP 0 >/work/o 2>&1; hasi 'unknown\|not allowed\|disabled\|ERR' && ok debug-command-refused || bad debug-command-refused
good CONFIG GET tls-auth-clients >/work/o; has '^yes$' && ok config-tls-auth-clients-yes || bad config-tls-auth-clients-yes
good CONFIG GET port >/work/o; tail -1 /work/o | grep -q '^0$' && ok config-plain-port-0 || bad config-plain-port-0
good CONFIG GET tls-port >/work/o; tail -1 /work/o | grep -q '^6380$' && ok config-tls-port-6380 || bad config-tls-port-6380
good CONFIG GET tls-protocols >/work/o; has 'TLSv1.2 TLSv1.3' && ok config-tls-protocols || bad config-tls-protocols
good CONFIG GET requirepass >/work/o; [ "$(tail -1 /work/o | wc -c)" -gt 8 ] && ok config-requirepass-set || bad config-requirepass-set
REDISCLI_AUTH= timeout 8 $CLI -h 127.0.0.1 -p 6380 ping >/work/o 2>&1; has PONG && bad plaintext-6380-accepted || ok plaintext-6380-rejected
nc -z -w 2 127.0.0.1 6379 2>/dev/null && bad plaintext-6379-listening || ok no-listener-6379
cli /dev/null /dev/null $C/ca.crt ping >/work/o 2>&1; true
REDISCLI_AUTH="$TESTPW" timeout 8 $CLI --tls --cacert $C/ca.crt -h 127.0.0.1 -p 6380 ping >/work/o 2>&1; has PONG && bad no-client-cert-accepted || ok no-client-cert-rejected
cli $C/client-rogue.crt $C/client-rogue.key $C/ca.crt ping >/work/o 2>&1; has PONG && bad rogue-ca-client-accepted || ok rogue-ca-client-rejected
cli $C/client-expired.crt $C/client-expired.key $C/ca.crt ping >/work/o 2>&1; has PONG && bad expired-client-accepted || ok expired-client-rejected
cli $C/client-server.crt $C/client-server.key $C/rogue-ca.crt ping >/work/o 2>&1; has PONG && bad wrong-ca-server-trusted || ok wrong-ca-server-rejected
PW=wrong-password cli $C/client-server.crt $C/client-server.key $C/ca.crt ping >/work/o 2>&1; has PONG && bad wrong-password-accepted || ok wrong-password-rejected
PW= cli $C/client-server.crt $C/client-server.key $C/ca.crt ping >/work/o 2>&1; has PONG && bad no-password-accepted || ok no-password-rejected
for c in server repo-server application-controller probe; do cli $C/client-$c.crt $C/client-$c.key $C/ca.crt ping >/work/o 2>&1; has PONG && ok distinct-client-cert-$c || bad distinct-client-cert-$c; done
good SET k v EX 60 >/work/o; good GET k >/work/o; has '^v$' && ok cache-set-get || bad cache-set-get
good EXPIRE k 30 >/work/o; has '^1$' && ok cache-expire || bad cache-expire
good HSET h f v >/work/o; good HGET h f >/work/o; has '^v$' && ok cache-hset-hget || bad cache-hset-hget
good SCAN 0 >/work/o; has k && ok cache-scan || bad cache-scan
printf 'MULTI\nSET m 1\nINCR m\nEXEC\n' | REDISCLI_AUTH="$TESTPW" $CLI --tls --cacert $C/ca.crt --cert $C/client-server.crt --key $C/client-server.key -h 127.0.0.1 -p 6380 >/work/o 2>&1; has '^2$' && ok cache-multi-exec || bad cache-multi-exec
good PUBLISH ch msg >/work/o; has '^0$' && ok cache-publish || bad cache-publish
good INFO server >/work/o; has 'valkey_version:9.0.8' && ok cache-info-version || bad cache-info-version
good DEL k h m >/work/o; has '^3$' && ok cache-del || bad cache-del
# ACL regression (Redis 8.8.2 key-permission-bypass class): restricted user must not touch other keys
good ACL SETUSER lim on ">limpw" '~allowed:*' '+@all' >/work/o
good SET secret s1 >/dev/null; good ZADD secret 1 a >/dev/null; good GEOADD geo 13.36 38.11 p >/dev/null; good XADD stream '*' f v >/dev/null
lim(){ REDISCLI_AUTH=limpw timeout 8 $CLI --tls --cacert $C/ca.crt --cert $C/client-server.crt --key $C/client-server.key --user lim -h 127.0.0.1 -p 6380 "$@"; }
lim SORT secret >/work/o 2>&1; has NOPERM && ok acl-sort-denied || bad acl-sort-denied
lim SORT allowed:x STORE secret >/work/o 2>&1; has NOPERM && ok acl-sort-store-denied || bad acl-sort-store-denied
lim GEORADIUS allowed:g 0 0 1 km STORE secret >/work/o 2>&1; has NOPERM && ok acl-georadius-store-denied || bad acl-georadius-store-denied
lim GEORADIUS geo 13.36 38.11 10 km >/work/o 2>&1; has NOPERM && ok acl-georadius-read-denied || bad acl-georadius-read-denied
lim XREAD STREAMS stream 0 >/work/o 2>&1; has NOPERM && ok acl-xread-denied || bad acl-xread-denied
lim XREAD STREAMS allowed:s stream 0 0 >/work/o 2>&1; has NOPERM && ok acl-xread-mixed-denied || bad acl-xread-mixed-denied
grep -qi 'tls.*loaded\|Ready to accept' /work/server.log && ok server-log-ready || bad server-log-ready
good SHUTDOWN NOSAVE >/dev/null 2>&1
echo "SUMMARY failures=$fails"; exit $fails
