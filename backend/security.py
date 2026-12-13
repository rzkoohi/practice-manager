"""Authentication helpers: password hashing (PBKDF2), signed session
cookies and CSRF double-submit protection.
"""
import hashlib
import hmac
import os
import secrets

from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

PBKDF2_ITERATIONS = 240_000
SESSION_MAX_AGE = 7 * 24 * 3600  # 7 days


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'),
                             salt, PBKDF2_ITERATIONS)
    return 'pbkdf2${}${}${}'.format(
        PBKDF2_ITERATIONS, salt.hex(), dk.hex())


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt_hex, hash_hex = stored.split('$')
        if algo != 'pbkdf2':
            return False
        dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'),
                                 bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, AttributeError):
        return False


class SessionManager:
    def __init__(self, secret_key: str):
        self._serializer = URLSafeTimedSerializer(secret_key,
                                                  salt='practice-session')

    def make_token(self, user_id: int) -> str:
        return self._serializer.dumps({'uid': user_id,
                                       'nonce': secrets.token_hex(8)})

    def read_token(self, token: str):
        try:
            data = self._serializer.loads(token, max_age=SESSION_MAX_AGE)
            return data.get('uid')
        except (BadSignature, SignatureExpired):
            return None


def make_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def tokens_match(a: str, b: str) -> bool:
    return bool(a) and bool(b) and secrets.compare_digest(a, b)


def random_hex(n: int = 32) -> str:
    return os.urandom(n).hex()
