"""Bounded HTTP and TLS checks for locally configured endpoints."""
import http.client
import ssl
import time
from urllib.parse import urlsplit


def inspect_endpoint(url):
    info = {"url": url}
    connection = None
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username:
            raise ValueError("Invalid endpoint")
        started = time.monotonic()
        cls = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        connection = cls(parsed.hostname, parsed.port, timeout=3)
        connection.connect()
        if parsed.scheme == "https":
            cert = connection.sock.getpeercert()
            days = (ssl.cert_time_to_seconds(cert["notAfter"]) - time.time()) / 86400
            info["tls_days"] = int(days)
        path = (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
        connection.request("GET", path, headers={"User-Agent": "Sentry Monitor/1.0"})
        response = connection.getresponse()
        info["http"] = response.status
        info["latency_ms"] = round((time.monotonic() - started) * 1000)
        info["state"] = ("critical" if response.status >= 400 or info.get("tls_days", 30) < 3 else
                         "warning" if info.get("tls_days", 30) <= 21 else "ok")
    except (OSError, ValueError, http.client.HTTPException) as error:
        info.update(state="critical", error=type(error).__name__)
    finally:
        if connection:
            connection.close()
    return info
