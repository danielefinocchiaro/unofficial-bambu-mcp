"""Read-only access to the user's Bambu Lab account: the spools of the Filament Manager.

Bambu Studio (2.9 and later) and Bambu Handy keep that list in the cloud only: filament_inventory/spools.json in
Bambu Studio's folder is no longer written. So this module logs in as the Bambu apps do, with a code sent by email:
no password is asked or stored. The token is written to ~/.config/unofficial-bambu-mcp/cloud.json, readable by the
user only, and never returned; BAMBU_CLOUD_TOKEN (and BAMBU_CLOUD_REGION) override it. Nothing in the account is
changed. Bambu Lab does not document this API, so it can change.
"""
import json
import os
import time
import urllib.error
import urllib.request

TOKEN_FILE = os.path.expanduser("~/.config/unofficial-bambu-mcp/cloud.json")
HOSTS = {"global": "https://api.bambulab.com", "china": "https://api.bambulab.cn"}
USER_AGENT = "unofficial-bambu-mcp"          # the API turns away Python's default user agent
SPOOLS = "/v1/design-user-service/my/filament/v2"
NOT_LOGGED_IN = "not logged in to Bambu Lab: cloud_login(email) sends a code to that address, then cloud_login(email, code)"


class CloudError(RuntimeError):
    pass


def _host(region):
    if region not in HOSTS:
        raise CloudError(f"region must be one of {', '.join(HOSTS)}")
    return HOSTS[region]


def _call(method, url, body=None, token=None):
    """(HTTP status, JSON answer). Errors of the API come back as a status, not as an exception."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    except (urllib.error.URLError, TimeoutError) as e:
        raise CloudError(f"Bambu Lab's cloud cannot be reached: {getattr(e, 'reason', e)}") from None
    try:
        return status, json.loads(raw) if raw else {}
    except ValueError:
        return status, {"message": raw[:200].decode(errors="replace")}


def _why(answer):
    return answer.get("message") or answer.get("error") or answer.get("detail") or "no reason given"


def request_code(email, region="global"):
    """Ask Bambu Lab to email a login code to the account's address."""
    status, answer = _call("POST", _host(region) + "/v1/user-service/user/sendemail/code",
                           {"email": email, "type": "codeLogin"})
    if status != 200:
        raise CloudError(f"Bambu Lab did not send the code (HTTP {status}): {_why(answer)}")


def login(email, code, region="global"):
    """Log in with the emailed code and keep the token. Returns when it expires (epoch seconds, or None)."""
    status, answer = _call("POST", _host(region) + "/v1/user-service/user/login", {"account": email, "code": code})
    if status == 400 and answer.get("code") == 1:
        raise CloudError("the code has expired: cloud_login(email) sends a new one")
    if status == 400 and answer.get("code") == 2:
        raise CloudError("the code is not right")
    if answer.get("loginType") == "tfa":
        raise CloudError("this account uses two-factor authentication, which is not supported yet")
    token = answer.get("accessToken")
    if status != 200 or not token:
        raise CloudError(f"Bambu Lab refused the login (HTTP {status}): {_why(answer)}")
    expires = int(time.time()) + int(answer["expiresIn"]) if answer.get("expiresIn") else None
    _save({"region": region, "token": token, "expires": expires})
    return expires


def _save(data):
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.chmod(TOKEN_FILE, 0o600)                                         # also when the file was already there


def logout():
    """Forget the token. True if there was one."""
    try:
        os.remove(TOKEN_FILE)
        return True
    except FileNotFoundError:
        return False


def _session():
    """(token, region)."""
    if os.environ.get("BAMBU_CLOUD_TOKEN"):
        return os.environ["BAMBU_CLOUD_TOKEN"], os.environ.get("BAMBU_CLOUD_REGION", "global")
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        raise CloudError(NOT_LOGGED_IN) from None
    if not data.get("token"):
        raise CloudError(NOT_LOGGED_IN)
    if data.get("expires") and data["expires"] < time.time():
        raise CloudError("the Bambu Lab login has expired: " + NOT_LOGGED_IN.split(": ", 1)[1])
    return data["token"], data.get("region", "global")


def spools():
    """The account's spools as the API gives them (a list of dicts), and how many it says there are."""
    token, region = _session()
    status, answer = _call("GET", _host(region) + SPOOLS, token=token)
    if status == 401:
        raise CloudError("Bambu Lab no longer accepts the login: " + NOT_LOGGED_IN.split(": ", 1)[1])
    if status != 200:
        raise CloudError(f"Bambu Lab did not give the spools (HTTP {status}): {_why(answer)}")
    hits = answer.get("hits") or []
    return hits, answer.get("total", len(hits))
