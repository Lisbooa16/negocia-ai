import hashlib
import re
import secrets

from modules.consumer_access.domain.entities import ConsumerAccessError


def generate_grant() -> str:
    return "cg1_" + secrets.token_urlsafe(32)


def generate_session() -> str:
    return "cs1_" + secrets.token_urlsafe(32)


def digest(credential: str, kind: str) -> str:
    if not isinstance(credential, str) or not re.fullmatch(
        rf"{kind}1_[A-Za-z0-9_-]{{42}}[AEIMQUYcgkosw048]", credential
    ):
        raise ConsumerAccessError()
    return hashlib.sha256(credential.encode("ascii")).hexdigest()
