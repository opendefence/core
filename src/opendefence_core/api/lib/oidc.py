"""OpenID Provider: the ID token signing key and the Authorization Code Flow, which authlib runs.

authlib is synchronous. `authorize` and `token` read and write the Kubernetes resources around its calls.
"""

import hmac
import json
import secrets
import time
from base64 import b64decode, b64encode
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import asdict, dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Any, override

from authlib.oauth2 import OAuth2Error
from authlib.oauth2.rfc6749 import (
    AuthorizationCodeMixin,
    AuthorizationServer,
    AuthorizationSessionMixin,
    ClientMixin,
    OAuth2Payload,
    OAuth2Request,
    list_to_scope,
    scope_to_list,
)
from authlib.oauth2.rfc6749.grants import AuthorizationCodeGrant
from authlib.oauth2.rfc6750 import BearerTokenGenerator
from authlib.oauth2.rfc7636 import CodeChallenge
from authlib.oidc.core import OpenIDCode, UserInfo
from cloudcoil.apimachinery import ObjectMeta
from cloudcoil.errors import ResourceNotFound
from cloudcoil.models.kubernetes.core.v1 import Secret
from joserfc.jwk import RSAKey
from starlette.responses import JSONResponse, Response

from lib_opendefence_core.models.v1alpha1 import User
from opendefence_core import oidc
from opendefence_core.api.config import get_api_config
from opendefence_core.api.lib.integrations import list_integrations
from opendefence_core.config import get_core_config
from opendefence_core.naming import OIDC_CODE_NAMESPACE

ALGORITHM = "RS256"
# The claims that each scope adds to the ID token
CLAIMS = {
    "openid": ("sub",),
    "profile": ("preferred_username", "name"),
    "groups": ("groups",),
    "roles": ("roles",),
}
CODE_CHALLENGE_METHODS = ["S256"]
CODE_LIFETIME = 60  # seconds


def signing_key() -> RSAKey:
    """The mounted RSA key, loaded again when the file changes. Its key id is its RFC 7638 thumbprint."""
    path = get_api_config().oidc_signing_key_path
    return _load(path, path.stat().st_mtime_ns)


# A load checks the RSA key, which takes tens of milliseconds
@lru_cache(maxsize=1)
def _load(path: Path, _modified: int) -> RSAKey:
    key = RSAKey.import_key(path.read_bytes(), {"use": "sig", "alg": ALGORITHM})
    key.ensure_kid()
    return key


async def redirect_uris() -> dict[str, frozenset[str]]:
    """The redirect URIs of each OIDC client, by client id."""
    domain = get_core_config().domain
    return {
        integration.name: frozenset(
            f"https://{'app.' if uri.domain == 'App' else ''}{domain}{uri.path}"
            for uri in integration.spec.oidc.redirect_uris
        )
        for integration in await list_integrations()
        if integration.name and integration.spec.oidc
    }


@dataclass(frozen=True)
class _Code(AuthorizationCodeMixin):
    """An authorization code and the authentication request that it answers."""

    client_id: str
    redirect_uri: str
    scope: str
    user: str
    nonce: str | None
    auth_time: int | None
    code_challenge: str | None
    code_challenge_method: str | None
    expires_at: float

    @override
    def get_redirect_uri(self) -> str:
        return self.redirect_uri

    @override
    def get_scope(self) -> str:
        return self.scope

    def get_nonce(self) -> str | None:
        return self.nonce

    def get_auth_time(self) -> int | None:
        return self.auth_time

    def get_acr(self) -> None:
        return None

    def get_amr(self) -> None:
        return None


def _secret_name(code: str) -> str:
    """Codes are stored under their hash, so a reader of the Secrets cannot use one."""
    return sha256(code.encode()).hexdigest()


def _stored(secret: Secret) -> _Code:
    return _Code(**json.loads(b64decode((secret.data or {})["code"])))


async def _save_code(code: str, item: _Code) -> None:
    """Store the code as a Secret that each API replica reads, and delete the expired ones."""
    now = time.time()
    async for secret in await Secret.async_list(namespace=OIDC_CODE_NAMESPACE):
        if _stored(secret).expires_at < now:
            with suppress(ResourceNotFound):
                await Secret.async_delete(secret.name or "", OIDC_CODE_NAMESPACE)
    await Secret(
        metadata=ObjectMeta(name=_secret_name(code), namespace=OIDC_CODE_NAMESPACE),
        data={"code": b64encode(json.dumps(asdict(item)).encode()).decode()},
    ).async_create()


async def _take_code(code: str) -> _Code | None:
    """Read the code and delete it. Kubernetes deletes a Secret once, so only one token request gets the code."""
    try:
        secret = await Secret.async_get(_secret_name(code), OIDC_CODE_NAMESPACE)
        await Secret.async_delete(_secret_name(code), OIDC_CODE_NAMESPACE)
    except ResourceNotFound:
        return None
    return _stored(secret)


class _RegisteredClient(ClientMixin):
    """The provider's record of one client id. Without redirect URIs the id is no OIDC client, and each check fails."""

    def __init__(self, client_id: str, uris: frozenset[str]) -> None:
        self.client_id = client_id
        self.uris = uris

    @override
    def get_client_id(self) -> str:
        return self.client_id

    @override
    def get_default_redirect_uri(self) -> None:
        return None

    @override
    def get_allowed_scope(self, scope: str | None) -> str:
        return list_to_scope([name for name in scope_to_list(scope) or [] if name in CLAIMS])

    @override
    def check_redirect_uri(self, redirect_uri: str) -> bool:
        return redirect_uri in self.uris

    @override
    def check_client_secret(self, client_secret: str) -> bool:
        # The same work for each name, so the answer and its time do not tell if an Integration exists
        correct = hmac.compare_digest(client_secret.encode(), oidc.client_secret(self.client_id).encode())
        return correct and bool(self.uris)

    @override
    def check_endpoint_auth_method(self, method: str, endpoint: str) -> bool:
        return method in AuthorizationCodeGrant.TOKEN_ENDPOINT_AUTH_METHODS

    @override
    def check_response_type(self, response_type: str) -> bool:
        return response_type == "code"

    @override
    def check_grant_type(self, grant_type: str) -> bool:
        return grant_type == AuthorizationCodeGrant.GRANT_TYPE


class _Payload(OAuth2Payload):
    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        self._data = dict(pairs)
        self._datalist: dict[str, list[str]] = {}
        for key, value in pairs:
            self._datalist.setdefault(key, []).append(value)

    @property
    @override
    def data(self) -> dict[str, str]:
        return self._data

    @property
    @override
    def datalist(self) -> dict[str, list[str]]:
        return self._datalist


class _Request(OAuth2Request[_RegisteredClient, User]):
    """The parameters of one request, with the stored code of a token request and the User of that code."""

    def __init__(
        self,
        method: str,
        *,
        query: list[tuple[str, str]] | None = None,
        form: list[tuple[str, str]] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        # authlib refuses a URI without TLS, and the API sees plain HTTP behind Traefik
        super().__init__(method, oidc.issuer(), headers=headers)
        self._args = dict(query or [])
        self._form = dict(form or [])
        self.payload = _Payload([*(query or []), *(form or [])])
        self.code: _Code | None = None
        self.code_user: User | None = None

    @property
    @override
    def args(self) -> dict[str, str]:
        return self._args

    @property
    @override
    def form(self) -> dict[str, str]:
        return self._form


class _Session(AuthorizationSessionMixin):
    """One authorize request. The User shows their user certificate in it: that is the login and the consent."""

    def __init__(self, user: User) -> None:
        super().__init__()
        self._user = user
        self._now = time.time()

    @override
    def get_user(self) -> User:
        return self._user

    @override
    def get_request_time(self, request: OAuth2Request[Any, Any]) -> float:
        return self._now

    @override
    def get_interaction_time(self, request: OAuth2Request[Any, Any], interaction: str) -> float:
        return self._now


class _CodeGrant(AuthorizationCodeGrant[_RegisteredClient, User, _Code]):
    issued: tuple[str, _Code] | None = None

    @override
    def save_authorization_code(self, code: str, request: OAuth2Request[_RegisteredClient, User]) -> None:
        """Keep the code on the grant: `authorize` stores it."""
        data = request.payload.data
        self.issued = (
            code,
            _Code(
                client_id=request.client.get_client_id(),
                redirect_uri=data["redirect_uri"],
                scope=request.scope or "",
                user=request.user.name or "",
                nonce=data.get("nonce"),
                auth_time=request.auth_time,
                code_challenge=data.get("code_challenge"),
                code_challenge_method=data.get("code_challenge_method"),
                expires_at=time.time() + CODE_LIFETIME,
            ),
        )

    @override
    def query_authorization_code(self, code: str, client: _RegisteredClient) -> _Code | None:
        found: _Code | None = self.request.code
        if found and found.client_id == client.get_client_id() and found.expires_at >= time.time():
            return found
        return None

    @override
    def delete_authorization_code(self, authorization_code: _Code) -> None:
        """`token` deleted the code when it read it."""

    @override
    def authenticate_user(self, authorization_code: _Code) -> User | None:
        user: User | None = self.request.code_user
        if user is None or user.name != authorization_code.user or user.spec.revoked_at:
            return None
        return user


class _IdToken(OpenIDCode[_RegisteredClient, User, _Code]):
    @override
    def exists_nonce(self, nonce: str, request: OAuth2Request[_RegisteredClient, User]) -> bool:
        """The OIDC client checks the nonce. Core keeps no list of the used ones."""
        return False

    @override
    def get_client_claims(self, client: _RegisteredClient) -> dict[str, Any]:
        return {"iss": oidc.issuer(), "exp": int(time.time()) + get_api_config().oidc_id_token_lifetime}

    @override
    def generate_user_info(self, user: User, scope: str, claims: dict[str, Any] | None = None) -> UserInfo:
        status = user.status
        values = {
            "sub": user.name,  # The User name is the identity (ADR 0002)
            "preferred_username": user.name,
            "name": user.spec.callsign,
            "groups": [ref.name for ref in status.effective_groups] if status else [],
            "roles": [ref.name for ref in status.effective_roles] if status else [],
        }
        wanted = {claim for name in scope_to_list(scope) or [] for claim in CLAIMS.get(name, ())}
        return UserInfo({claim: value for claim, value in values.items() if claim in wanted})


class _Pkce(CodeChallenge):
    SUPPORTED_CODE_CHALLENGE_METHOD = CODE_CHALLENGE_METHODS


def _access_token(**_: object) -> str:
    return secrets.token_urlsafe(32)


class _Provider(AuthorizationServer[_RegisteredClient, User, Response]):
    """authlib's authorization server over the OIDC clients of one request."""

    def __init__(self, uris: Mapping[str, frozenset[str]]) -> None:
        super().__init__()
        self._uris = uris
        # OAuth requires an access token in the answer. Nothing accepts this one: core has no userinfo endpoint.
        self.register_token_generator("default", BearerTokenGenerator(_access_token))
        self.register_grant(_CodeGrant, [_IdToken(), _Pkce()])

    @override
    def query_client(self, client_id: str) -> _RegisteredClient:
        """Each name gets a client, so an unknown one fails like a wrong secret: the list of Integrations is secret."""
        return _RegisteredClient(client_id, self._uris.get(client_id, frozenset()))

    @override
    def save_token(self, token: dict[str, Any], request: OAuth2Request[_RegisteredClient, User]) -> None:
        pass

    @override
    def send_signal(self, name: str, *args: Any, **kwargs: Any) -> None:
        pass

    @override
    def resolve_jwks(self) -> RSAKey:
        return signing_key()

    @override
    def create_oauth2_request(self, request: Any) -> OAuth2Request[_RegisteredClient, User]:
        return request

    @override
    def handle_response(
        self, status: int | None, body: dict[str, Any] | str | None, headers: list[tuple[str, str]]
    ) -> Response:
        response = JSONResponse if isinstance(body, dict) else Response
        return response(body, status_code=status or 200, headers=dict(headers))


async def authorize(query: list[tuple[str, str]], user: User, uris: Mapping[str, frozenset[str]]) -> Response:
    """Answer the authentication request of a User: a redirect with a code, or an error."""
    provider = _Provider(uris)
    request = _Request("GET", query=query)
    try:
        grant = provider.get_consent_grant(request, session=_Session(user))
    except OAuth2Error as error:
        return provider.handle_error_response(request, error)
    response = provider.create_authorization_response(request, grant_user=user, grant=grant)
    if isinstance(grant, _CodeGrant) and grant.issued:
        await _save_code(*grant.issued)
    return response


async def token(
    headers: Mapping[str, str], form: list[tuple[str, str]], uris: Mapping[str, frozenset[str]]
) -> Response:
    """Answer a token request: the ID token for a code of this OIDC client, or an error."""
    request = _Request("POST", form=form, headers=headers)
    request.code = await _take_code(dict(form).get("code", ""))
    if request.code:
        with suppress(ResourceNotFound):
            request.code_user = await User.async_get(request.code.user)
    return _Provider(uris).create_token_response(request)
