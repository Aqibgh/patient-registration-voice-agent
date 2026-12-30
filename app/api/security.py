"""Access checks for the API, the dashboard and Vapi's webhooks."""
import base64
import binascii
import secrets

from fastapi import Header, HTTPException

from app.config import get_settings


def same(given: str | None, expected: str) -> bool:
    return secrets.compare_digest((given or "").encode(), expected.encode())


def require_api_key(
    x_api_key: str | None = Header(default=None), authorization: str | None = Header(default=None)
) -> None:
    """Open when API_KEY is empty. Otherwise accept the X-API-Key header, or the key
    as a Basic password so the dashboard works in a browser."""
    expected = get_settings().api_key
    if not expected or same(x_api_key, expected):
        return
    scheme, _, encoded = (authorization or "").partition(" ")
    if scheme.lower() == "basic":
        try:
            password = base64.b64decode(encoded).decode().partition(":")[2]
        except (binascii.Error, UnicodeDecodeError):
            password = ""
        if same(password, expected):
            return
    raise HTTPException(401, "A valid API key is required.", headers={"WWW-Authenticate": "Basic"})


def require_vapi_secret(x_vapi_secret: str | None = Header(default=None)) -> None:
    """Always required: with no secret configured, every webhook is refused."""
    expected = get_settings().vapi_webhook_secret
    if not expected or not same(x_vapi_secret, expected):
        raise HTTPException(401, "Invalid webhook secret.")
