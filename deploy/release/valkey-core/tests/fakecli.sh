#!/bin/sh
# Test double for valkey-cli that applies REAL certificate verification (openssl verify against the --cacert it is given),
# i.e. it behaves like a Valkey server enforcing mTLS. FAKE_FAIL_KILL=1: CLIENT KILL errors. FAKE_ACCEPT_ALL=1: server ignores trust (unenforced).
ca=; cert=
while [ $# -gt 0 ]; do case "$1" in --cacert) ca=$2; shift;; --cert) cert=$2; shift;; --tls|--key|-h|-p) [ "$1" = --tls ] || shift;; *) break;; esac; shift; done
echo "$@" >> "$FAKE_LOG"
if [ "$FAKE_CONNECTION_FAILURE" = 1 ] && [ "$1" = PING ]; then echo "Connection refused" >&2; exit 1; fi
if [ "$FAKE_ACCEPT_ALL" != 1 ]; then openssl verify -CAfile "$ca" "$cert" >/dev/null 2>&1 || { echo "tls: alert unknown ca" >&2; exit 1; }; fi
case "$1 $2" in "CLIENT KILL") [ "$FAKE_FAIL_KILL" = 1 ] && exit 1; echo OK;; "CONFIG SET") echo OK;; PING*) echo PONG;; *) echo OK;; esac
