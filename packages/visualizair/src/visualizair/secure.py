"""Certificates for downloads: those that the system trusts.

Python's own choice fails on some computers. The one from python.org for macOS brings no certificates, a new Windows gets
them only when one of its own programs asks, and those of a company are known to the system alone.
"""

from __future__ import annotations

import ssl
import urllib.error
import urllib.request

import truststore


def https_handler() -> urllib.request.HTTPSHandler:
    """For ``urllib.request.build_opener``."""
    return urllib.request.HTTPSHandler(context=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))


def certificate_problem(error: BaseException, host: str) -> str | None:
    """What to tell the user if a download failed because of a certificate, else None. Trying again would not help."""
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if not isinstance(reason, ssl.SSLCertVerificationError):
        return None
    why = str(getattr(reason, "verify_message", None) or reason.args[-1]).strip().rstrip(".")
    return (
        f"This computer does not trust the certificate of {host} ({why}). Check the date and time of this"
        " computer. In the network of a company, its own certificate may have to be installed in the system first."
    )
