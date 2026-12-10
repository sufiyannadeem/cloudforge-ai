"""Bounded transient retries for Linux hosted acquisition; callers retain URL/integrity policy.

Request budgets include redirect hops and retries. Transfer reservations charge cap+1
for every wire request, even failed opens, redirects and partial reads. This deliberately
conservative bound does not claim to measure TLS/header traffic. No exception text or
query/userinfo is logged. A wall timer bounds DNS, connect, redirects and slow reads.
"""
import errno
import hashlib
import http.client
import signal
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager

ATTEMPTS = 3
ATTEMPT_SECONDS = 30
OBJECT_SECONDS = 100
SESSION_SECONDS = 600
BACKOFF = (1, 2)


class AcquisitionError(SystemExit):
    pass


class NotFound(AcquisitionError):
    pass


def source_id(url):
    p = urllib.parse.urlsplit(url)
    return f'{p.hostname} source={hashlib.sha256(url.encode()).hexdigest()[:16]}'


def transient(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (408, 429, 500, 502, 503, 504)
    if isinstance(exc, urllib.error.URLError):
        return transient(exc.reason)
    if isinstance(exc, ssl.SSLError):
        return False
    if isinstance(exc, socket.gaierror):
        return exc.errno == socket.EAI_AGAIN
    return (isinstance(exc, (TimeoutError, ConnectionError, http.client.IncompleteRead,
                             http.client.RemoteDisconnected))
            or isinstance(exc, OSError) and exc.errno in
            (errno.ETIMEDOUT, errno.ECONNRESET, errno.ECONNABORTED, errno.ECONNREFUSED,
             errno.ENETUNREACH, errno.EHOSTUNREACH))


@contextmanager
def wall_limit(seconds):
    # These CLI callers run on Linux's main thread. Refuse conflicting timers.
    if signal.getitimer(signal.ITIMER_REAL) != (0.0, 0.0):
        raise AcquisitionError('FAIL: acquisition wall timer already active')
    old = signal.getsignal(signal.SIGALRM)
    def expire(signum, frame):
        raise TimeoutError('acquisition wall deadline')
    signal.signal(signal.SIGALRM, expire)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


class Budget:
    def __init__(self, cap, requests, *, seconds=SESSION_SECONDS):
        self.cap = cap
        self.maximum_requests = requests
        self.requests = 0
        self.reserved_bytes = 0
        self.deadline = None
        self.seconds = seconds

    def charge(self):
        if self.requests >= self.maximum_requests:
            raise AcquisitionError('FAIL: acquisition request cap (includes retries/redirects)')
        self.requests += 1
        self.reserved_bytes += self.cap + 1

    def get(self, opener, url):
        if self.deadline is None:
            self.deadline = time.monotonic() + self.seconds
        end = min(self.deadline, time.monotonic() + OBJECT_SECONDS)
        label = source_id(url)
        budget = self
        class Count(urllib.request.BaseHandler):
            def http_request(self, request):
                budget.charge()
                return request
            https_request = http_request
        # Install once per opener; never replace its redirect/proxy policy.
        marker = '_bounded_acquisition_budget'
        previous = getattr(opener, marker, None)
        if previous is not self:
            if previous is not None:
                raise AcquisitionError('FAIL: opener budget changed')
            opener.add_handler(Count())
            setattr(opener, marker, self)
        for attempt in range(1, ATTEMPTS + 1):
            remaining = end - time.monotonic()
            if remaining <= 0:
                raise AcquisitionError(f'FAIL: {label} overall deadline')
            print(f'acquire {label} attempt={attempt}/{ATTEMPTS}', file=sys.stderr, flush=True)
            try:
                with wall_limit(min(ATTEMPT_SECONDS, remaining)):
                    with opener.open(url, timeout=min(ATTEMPT_SECONDS, remaining)) as response:
                        data = bytearray()
                        while len(data) <= self.cap:
                            chunk = response.read(min(65536, self.cap + 1 - len(data)))
                            if not chunk:
                                break
                            data.extend(chunk)
                        if len(data) > self.cap:
                            raise AcquisitionError(f'FAIL: {label} object too large')
                        length = response.headers.get('Content-Length')
                        if length is not None and int(length) != len(data):
                            raise http.client.IncompleteRead(bytes(data))
                        return bytes(data)
            except Exception as exc:
                retry = transient(exc)
                reason = (f'HTTP {exc.code}' if isinstance(exc, urllib.error.HTTPError)
                          else 'URLError/' + type(exc.reason).__name__ if isinstance(exc, urllib.error.URLError)
                          else type(exc).__name__)
                if isinstance(exc, urllib.error.HTTPError):
                    exc.close()
                print(f'acquire {label} attempt={attempt} failure={reason} transient={retry}',
                      file=sys.stderr, flush=True)
                if isinstance(exc, urllib.error.HTTPError) and exc.code == 404:
                    raise NotFound(f'FAIL: {label} HTTP 404') from None
                if not retry or attempt == ATTEMPTS:
                    raise AcquisitionError(f'FAIL: {label} acquisition exhausted/non-transient ({reason})') from None
                delay = BACKOFF[attempt - 1]
                if time.monotonic() + delay >= end:
                    raise AcquisitionError(f'FAIL: {label} overall deadline') from None
                time.sleep(delay)
