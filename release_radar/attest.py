"""Apple App Attest verification with one-time server challenges."""

import base64
import hashlib
from pathlib import Path

import cbor2
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from OpenSSL import crypto


def digest(value):
    return hashlib.sha256(value).digest()


def require(condition):
    if not condition:
        raise ValueError("Invalid app proof")


def register(proof, key_id, app_id, challenge, development):
    obj = cbor2.loads(proof)
    require(obj["fmt"] == "apple-appattest")
    leaf, intermediate = map(x509.load_der_x509_certificate, obj["attStmt"]["x5c"])
    root = x509.load_pem_x509_certificate(Path(__file__).with_name("apple-root.crt").read_bytes())
    store = crypto.X509Store()
    store.add_cert(crypto.X509.from_cryptography(root))
    crypto.X509StoreContext(
        store, crypto.X509.from_cryptography(leaf), [crypto.X509.from_cryptography(intermediate)]
    ).verify_certificate()
    auth = obj["authData"]
    nonce = digest(auth + digest(challenge))
    ext = leaf.extensions.get_extension_for_oid(x509.ObjectIdentifier("1.2.840.113635.100.8.2"))
    require(ext.value.value == bytes.fromhex("3024a1220420") + nonce)
    key = leaf.public_key()
    require(isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1))
    raw = key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    credential = base64.b64decode(key_id, validate=True)
    require(digest(raw) == credential and auth[:32] == digest(app_id.encode()))
    require(auth[32] & 64 and auth[33:37] == bytes(4))
    require(auth[37:53] == (b"appattestdevelop" if development else b"appattest" + bytes(7)))
    require(auth[53:55] == bytes([0, 32]) and auth[55:87] == credential)
    return raw


def verify(proof, public_key, app_id, payload):
    obj = cbor2.loads(proof)
    auth = obj["authenticatorData"]
    # Apple can append extensions. Verify the signature over the complete buffer.
    require(37 <= len(auth) <= 4096 and auth[:32] == digest(app_id.encode()))
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public_key)
    nonce = digest(auth + digest(payload))
    key.verify(obj["signature"], nonce, ec.ECDSA(hashes.SHA256()))
    return int.from_bytes(auth[33:37], "big")
