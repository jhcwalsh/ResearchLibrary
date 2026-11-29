"""The app's own check of the Cloudflare Access sign-in.

On the Mini the app sits behind Cloudflare Access, which adds a signed token to
every request it lets through. This page can write to Zotero and spend API credit,
so it does not take Cloudflare's word for it being configured: with
AUTH_MODE=cloudflare it verifies that token itself and refuses anything else. A
missing or mistaken Access policy then shows a refusal, not the library.

AUTH_MODE unset or "off" (the PC) checks nothing.
"""
HEADER = "cf-access-jwt-assertion"
DEFAULT_TEAM = "lazyeconomist"

_jwk_clients: dict = {}


def _issuer(team: str) -> str:
    return f"https://{team}.cloudflareaccess.com"


def _cloudflare_key(team: str):
    """Look a token's signing key up in the team's published certificates (cached per team)."""
    import jwt

    client = _jwk_clients.get(team)
    if client is None:
        client = _jwk_clients[team] = jwt.PyJWKClient(f"{_issuer(team)}/cdn-cgi/access/certs", timeout=10)
    return lambda token: client.get_signing_key_from_jwt(token).key


def decode_cloudflare(token: str, aud: str, team: str, key_for=None) -> dict:
    """The token's claims if it is a valid Access token for this application; raises otherwise."""
    import jwt

    key_for = key_for or _cloudflare_key(team)
    return jwt.decode(token, key_for(token), algorithms=["RS256"], audience=aud, issuer=_issuer(team),
                      options={"require": ["exp", "aud", "iss"]})


def access_problem(headers, env, decode=decode_cloudflare) -> str | None:
    """None to let the request through, or the sentence to show in place of the app."""
    mode = (env.get("AUTH_MODE") or "off").strip().lower()
    if mode == "off":
        return None
    if mode != "cloudflare":
        return f"AUTH_MODE is set to '{mode}', which is not a mode this app knows. Nothing is shown."
    aud = (env.get("CF_ACCESS_AUD") or "").strip()
    if not aud:
        return "This app is set to require a Cloudflare sign-in but CF_ACCESS_AUD is not set. Nothing is shown."
    team = (env.get("CF_ACCESS_TEAM_DOMAIN") or "").strip() or DEFAULT_TEAM
    token = next((v for k, v in dict(headers).items() if k.lower() == HEADER and v), None)
    if not token:
        return "Not signed in. Open this page through its Cloudflare address."
    try:
        decode(token, aud, team)
    except Exception:  # bad token, wrong application, expired, or the certificates could not be fetched
        return "Your sign-in could not be verified. Reload the page to sign in again."
    return None
