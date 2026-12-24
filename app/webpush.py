"""Web Push: notifications that reach a phone or computer while LANTERN is closed.

The standard pieces, with nothing but `cryptography` and httpx:
- RFC 8030: the browser gives us a subscription (an https endpoint at its push
  service, plus two keys). We POST to that endpoint; the push service wakes the
  device and the service worker (static/sw.js) shows the notification.
- RFC 8291: the payload is end-to-end encrypted (ECDH P-256 + HKDF + AES-128-GCM,
  "aes128gcm"), so the push service (Google, Apple, Mozilla, Microsoft) can't
  read it.
- RFC 8292 (VAPID): each request is signed with this server's own key pair, so
  only this server can push to the subscriptions it was given. The pair is made
  on first use and kept in the account store (main.py `_vapid`).

The algorithms (P-256 ECDH, ES256 = P-256 + SHA-256, HKDF-SHA-256, AES-128-GCM)
are fixed by these RFCs and by every browser and push service: the browser makes
the P-256 subscription keys, and the push services accept only ES256 VAPID
signatures. They can't be swapped for other curves or hashes without breaking
delivery.

Endpoints are limited to the real push services, so a subscription can never
point this server at anything else (no SSRF). `cryptography` missing → AVAILABLE
is False and LANTERN carries on without phone notifications.
"""
from __future__ import annotations

import base64
import json
import os
import struct
import time
from typing import Optional
from urllib.parse import urlsplit

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    AVAILABLE = True
except Exception:                      # not installed: no phone notifications
    AVAILABLE = False

# The push services browsers actually use. Exact hosts, plus a few suffixes.
PUSH_HOSTS = {"fcm.googleapis.com", "android.googleapis.com", "updates.push.services.mozilla.com",
              "push.services.mozilla.com", "web.push.apple.com"}
PUSH_SUFFIXES = (".notify.windows.com", ".push.apple.com", ".push.services.mozilla.com")
EXTRA_HOSTS: set = set()              # tests only: "127.0.0.1:port" (plain http allowed there)

RECORD_SIZE = 4096
MAX_PAYLOAD = 3000                    # push services cap the whole body at 4 KB
JWT_LIFETIME = 3600                   # a fresh signature for every send; Apple wants short ones


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s) -> bytes:
    s = str(s or "").strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# --- keys ---------------------------------------------------------------------------

def generate_vapid() -> dict:
    """A new VAPID key pair: {private: raw 32 bytes, public: uncompressed point}, base64url."""
    priv = ec.generate_private_key(ec.SECP256R1())
    return {"private": b64u(priv.private_numbers().private_value.to_bytes(32, "big")),
            "public": b64u(_public_bytes(priv))}


def _private_key(raw: bytes):
    return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())


def _public_bytes(priv) -> bytes:
    return priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _public_key(raw: bytes):
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)


# --- subscriptions --------------------------------------------------------------------

def endpoint_ok(url: str) -> bool:
    """An https URL at a known push service (or a test host)."""
    try:
        u = urlsplit(str(url or ""))
    except ValueError:
        return False
    if u.netloc in EXTRA_HOSTS:
        return u.scheme in ("http", "https")
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host or u.username or u.password or (u.port not in (None, 443)):
        return False
    return host in PUSH_HOSTS or any(host.endswith(s) for s in PUSH_SUFFIXES)


def clean_subscription(sub) -> Optional[dict]:
    """The browser's PushSubscription JSON, checked: {endpoint, keys: {p256dh, auth}}.
    None if it isn't a usable subscription."""
    if not isinstance(sub, dict):
        return None
    endpoint = str(sub.get("endpoint") or "")
    keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
    if len(endpoint) > 2048 or not endpoint_ok(endpoint):
        return None
    try:
        p256dh, auth = unb64u(keys.get("p256dh")), unb64u(keys.get("auth"))
        if len(p256dh) != 65 or p256dh[0] != 4 or len(auth) != 16:
            return None
        _public_key(p256dh)              # a real point on P-256
    except Exception:
        return None
    return {"endpoint": endpoint, "keys": {"p256dh": b64u(p256dh), "auth": b64u(auth)}}


# --- RFC 8291 payload encryption -----------------------------------------------------------

def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(payload: bytes, p256dh: str, auth: str, salt: Optional[bytes] = None,
            server_private: Optional[bytes] = None) -> bytes:
    """The aes128gcm body for one push (one record). `salt` and `server_private`
    are for tests (the RFC's worked example); normally both are fresh each time."""
    ua_public, auth_secret = unb64u(p256dh), unb64u(auth)
    salt = salt or os.urandom(16)
    as_priv = _private_key(server_private) if server_private else ec.generate_private_key(ec.SECP256R1())
    as_public = _public_bytes(as_priv)
    ecdh_secret = as_priv.exchange(ec.ECDH(), _public_key(ua_public))
    ikm = _hkdf(auth_secret, ecdh_secret, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)      # 0x02: the last (only) record
    return salt + struct.pack("!IB", RECORD_SIZE, len(as_public)) + as_public + body


def decrypt(body: bytes, ua_private: bytes, auth: str) -> bytes:
    """The receiving side (what a browser does), for tests."""
    salt, rs, idlen = body[:16], struct.unpack("!I", body[16:20])[0], body[20]
    as_public, ct = body[21:21 + idlen], body[21 + idlen:]
    ua_priv = _private_key(ua_private)
    ua_public = _public_bytes(ua_priv)
    ecdh_secret = ua_priv.exchange(ec.ECDH(), _public_key(as_public))
    ikm = _hkdf(unb64u(auth), ecdh_secret, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    plain = AESGCM(cek).decrypt(nonce, ct, None)
    assert rs >= len(ct)
    return plain.rstrip(b"\x00")[:-1]                               # drop padding and the 0x02


# --- RFC 8292 (VAPID) -------------------------------------------------------------------

def vapid_authorization(endpoint: str, vapid: dict, contact: str, now: Optional[float] = None) -> str:
    """The Authorization header: a short ES256 JWT for this push service, plus our key."""
    u = urlsplit(endpoint)
    origin = f"https://{u.hostname}" if u.scheme == "https" and u.port in (None, 443) else f"{u.scheme}://{u.netloc}"
    seg = lambda obj: b64u(json.dumps(obj, separators=(",", ":")).encode())
    claims = {"aud": origin, "exp": int((now or time.time()) + JWT_LIFETIME), "sub": contact}
    signing_input = f"{seg({'typ': 'JWT', 'alg': 'ES256'})}.{seg(claims)}"
    der = _private_key(unb64u(vapid["private"])).sign(signing_input.encode(), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    jwt = f"{signing_input}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f"vapid t={jwt}, k={vapid['public']}"


def contact_for(host: str) -> str:
    """VAPID's `sub`: how a push service can reach the sender. The site's own
    address, never a person's email."""
    host = (host or "").split(":")[0].strip().lower()
    if not host or host in ("localhost", "127.0.0.1", "0.0.0.0") or host.endswith(".local"):
        return "https://localhost.localdomain"
    return f"https://{host}"


async def send(client, sub: dict, payload: dict, vapid: dict, contact: str,
               ttl: int = 86400, topic: str = "") -> int:
    """One push; returns the push service's HTTP status (0 if it couldn't be
    reached). 201 = accepted, 404/410 = the subscription is gone."""
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    if len(data) > MAX_PAYLOAD:
        raise ValueError("payload too large")
    body = encrypt(data, sub["keys"]["p256dh"], sub["keys"]["auth"])
    headers = {"TTL": str(int(ttl)), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
               "Urgency": "normal", "Authorization": vapid_authorization(sub["endpoint"], vapid, contact)}
    if topic:
        headers["Topic"] = topic        # a newer push replaces one still waiting
    try:
        r = await client.post(sub["endpoint"], content=body, headers=headers, timeout=15)
        return r.status_code
    except Exception:
        return 0
