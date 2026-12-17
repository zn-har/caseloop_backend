"""Single sign-on with OpenID Connect (authorization code flow + PKCE).

The provider only proves who the person is. Their Caseloop account, cases and
sessions stay in our own database in India; we keep just the provider's
stable subject id to recognise them next time.

A provider is switched on by setting its client id and secret. Google works
out of the box; Microsoft needs one specific tenant (work/school accounts),
because the multi-tenant endpoint has no single issuer to verify against.
"""
import base64
import hashlib
import secrets
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlencode

import httpx
import jwt

from .settings import setting, web_origin

TIMEOUT = httpx.Timeout(8.0)


@dataclass(frozen=True)
class Provider:
    key: str
    label: str
    discovery_url: str
    client_id: str
    client_secret: str
    # Whether the provider vouches for the email address, so we may match it to an
    # existing Caseloop account. Microsoft does not (the "nOAuth" takeover), so a
    # Microsoft sign-in only ever matches the account it created itself.
    trusts_email: bool


def configured_providers() -> dict[str, Provider]:
    providers = {}
    google_id, google_secret = setting("CASELOOP_GOOGLE_CLIENT_ID"), setting("CASELOOP_GOOGLE_CLIENT_SECRET")
    if google_id and google_secret:
        providers["google"] = Provider("google", "Google",
                                       "https://accounts.google.com/.well-known/openid-configuration",
                                       google_id, google_secret, trusts_email=True)
    tenant = setting("CASELOOP_MICROSOFT_TENANT_ID")
    ms_id, ms_secret = setting("CASELOOP_MICROSOFT_CLIENT_ID"), setting("CASELOOP_MICROSOFT_CLIENT_SECRET")
    if tenant and ms_id and ms_secret:
        providers["microsoft"] = Provider(
            "microsoft", "Microsoft",
            f"https://login.microsoftonline.com/{tenant}/v2.0/.well-known/openid-configuration", ms_id, ms_secret, trusts_email=False)
    return providers


@lru_cache(maxsize=8)
def discovery(url: str) -> dict:
    document = httpx.get(url, timeout=TIMEOUT).raise_for_status().json()
    if not document.get("issuer") or not document.get("jwks_uri"):
        raise ValueError("Incomplete OpenID configuration.")
    return document


@lru_cache(maxsize=8)
def signing_keys(jwks_uri: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(jwks_uri, cache_keys=True, lifespan=3600, timeout=8)


def callback_url(provider: Provider) -> str:
    # Through the web app's /v1 proxy, so the session cookie lands on the site the user is on.
    return f"{web_origin()}/v1/auth/sso/{provider.key}/callback"


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorization_url(provider: Provider, state: str, nonce: str, challenge: str) -> str:
    config = discovery(provider.discovery_url)
    query = urlencode({
        "response_type": "code", "client_id": provider.client_id, "redirect_uri": callback_url(provider),
        "scope": "openid email profile", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account",
    })
    return f"{config['authorization_endpoint']}?{query}"


@dataclass(frozen=True)
class VerifiedIdentity:
    subject: str
    email: str
    name: str
    email_trusted: bool


def verified_identity(provider: Provider, code: str, verifier: str, nonce: str) -> VerifiedIdentity:
    """Exchange the code and verify the ID token's signature, issuer, audience, expiry and nonce."""
    config = discovery(provider.discovery_url)
    tokens = httpx.post(config["token_endpoint"], timeout=TIMEOUT, data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": callback_url(provider),
        "client_id": provider.client_id, "client_secret": provider.client_secret, "code_verifier": verifier,
    }).raise_for_status().json()
    id_token = tokens["id_token"]
    key = signing_keys(config["jwks_uri"]).get_signing_key_from_jwt(id_token)
    claims = jwt.decode(id_token, key.key, algorithms=["RS256"], audience=provider.client_id,
                        issuer=config["issuer"], leeway=60,
                        options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]})
    if not secrets.compare_digest(str(claims["nonce"]), nonce):
        raise ValueError("Nonce mismatch.")
    email = str(claims.get("email") or claims.get("preferred_username") or "").strip().lower()
    if "@" not in email:
        raise ValueError("No email address in the token.")
    # An email the provider has not verified must never unlock an account here.
    email_verified = provider.trusts_email and claims.get("email_verified") is True
    if provider.trusts_email and not email_verified:
        raise ValueError("The provider has not verified this email address.")
    return VerifiedIdentity(subject=str(claims["sub"]), email=email,
                            name=str(claims.get("name") or email.split("@")[0])[:120],
                            email_trusted=email_verified)
