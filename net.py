"""Downloads over connections that are kept open, and the files they're kept in. A new secure connection takes several times as long as a small file, and the
first start reads hundreds of them; Python's urlopen makes one for each."""

import gzip
import http.client
import io
import os
import ssl
import threading
import time
import urllib.error
import urllib.request
from functools import lru_cache
from urllib.parse import urlsplit

IDLE_S = 30  # a connection unused for longer isn't trusted to still be open
_idle = {}  # host -> [(its connection, when it was last used)]
_lock = threading.Lock()


@lru_cache(maxsize=None)
def secure():
    """What a site's certificate is checked with: Windows' own certificates (reading them is slow enough to do once). Without the
    ones that have run out: Windows can have an old copy beside the good one, and Python takes the old one and turns the site away
    (GitHub, in 2026)."""
    out = ssl.create_default_context()
    now = time.time()
    good = [c for c, about in zip(out.get_ca_certs(binary_form=True), out.get_ca_certs())
            if ssl.cert_time_to_seconds(about["notAfter"]) > now]
    if good:
        flags, out = out.verify_flags, ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # (this kind checks the certificate and the name)
        out.verify_flags = flags
        out.load_verify_locations(cadata=b"".join(good))
    return out


@lru_cache(maxsize=None)
def _through_proxy():
    return bool(urllib.request.getproxies())


def save(file, data):
    """Write a file so that nobody ever reads half of it."""
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    for wait in (0.02, 0.1, 0.4, None):
        try:
            os.replace(tmp, file)
            return
        except PermissionError:  # (Windows, while something else has either file open: a virus scanner, another thread)
            if wait is None:
                tmp.unlink(missing_ok=True)
                if not file.exists():
                    raise
                return  # (these are kept downloads: the copy that's there does until the next one)
            time.sleep(wait)


def _take(host):
    """A connection to the host that's still open, or None."""
    with _lock:
        waiting = _idle.get(host) or []
        while waiting:
            connection, used = waiting.pop()
            if time.monotonic() - used < IDLE_S:
                return connection
            connection.close()
    return None


def get(url, headers=None, timeout=20):
    """What's at an address, as bytes. Raises what urlopen would: HTTPError for an answer like 404, URLError when the site
    can't be reached."""
    headers = {"Accept-Encoding": "gzip", **(headers or {})}
    parts = urlsplit(url)
    if parts.scheme != "https" or _through_proxy():
        return _plain(url, headers, timeout)
    where = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    while True:
        connection = _take(parts.netloc)
        kept = connection is not None
        if not kept:
            connection = http.client.HTTPSConnection(parts.netloc, timeout=timeout, context=secure())
        try:
            if kept:
                connection.sock.settimeout(timeout)
            connection.request("GET", where, headers=headers)
            answer = connection.getresponse()
            data = answer.read()
        except (OSError, http.client.HTTPException) as e:
            connection.close()
            if kept and not isinstance(e, TimeoutError):  # (the site had closed it meanwhile: another one)
                continue
            raise urllib.error.URLError(e) from e
        if answer.will_close:
            connection.close()
        else:
            with _lock:
                _idle.setdefault(parts.netloc, []).append((connection, time.monotonic()))
        if 300 <= answer.status < 400:  # it's somewhere else
            return _plain(url, headers, timeout)
        data = _unpacked(data, answer.headers)
        if answer.status >= 400:
            raise urllib.error.HTTPError(url, answer.status, answer.reason, answer.headers, io.BytesIO(data))
        return data


def _plain(url, headers, timeout):
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout, context=secure()) as answer:
        return _unpacked(answer.read(), answer.headers)


def _unpacked(data, headers):
    return gzip.decompress(data) if data and headers.get("Content-Encoding") == "gzip" else data
