"""An expired GLPI session is renewed once, and widened again (2026-11-21).

The final dashboard scan outlived the session: 1643 projects answered 401
ERROR_SESSION_TOKEN_INVALID. The renewal must restore the entity-root
widening before repeating the request - without it, marker searches go blind
to every other entity and dedup fails without a sound.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from clients.errors import GlpiError  # noqa: E402
from clients.glpi import GlpiClient  # noqa: E402


class Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


class FakeHttp:
    def __init__(self, expire_after: int):
        self.calls = []
        self.expire_after = expire_after
        self.token = "tok-session-renewal-1"

    def request(self, method, url, params=None, json=None, headers=None, timeout=None):
        path = url.split("apirest.php")[-1]
        self.calls.append((method, path, (headers or {}).get("Session-Token")))
        if path == "/initSession":
            self.token = "tok-session-renewal-" + str(len([c for c in self.calls if c[1] == "/initSession"]))
            return Resp(200, {"session_token": self.token})
        if headers.get("Session-Token") != self.token or (
            self.expire_after is not None and len(self.calls) > self.expire_after
            and self.token == "tok-session-renewal-1"
        ):
            return Resp(401, ["ERROR_SESSION_TOKEN_INVALID", "session_token parece ser inválido"])
        return Resp(200, {"ok": path})


def client(http):
    glpi = GlpiClient("https://glpi.example/apirest.php", "user", "app")
    glpi._http = http
    return glpi


def test_an_expired_session_is_renewed_and_widened_again():
    http = FakeHttp(expire_after=3)
    glpi = client(http)
    glpi.init_session()
    glpi.set_active_entity_root()

    assert glpi._request("GET", "/Project/1") == {"ok": "/Project/1"}
    assert glpi._request("GET", "/Project/2") == {"ok": "/Project/2"}

    paths = [c[1] for c in http.calls]
    assert paths.count("/initSession") == 2
    renew = len(paths) - 1 - paths[::-1].index("/initSession")
    assert paths[renew + 1] == "/changeActiveEntities", "widen before anything reads"
    assert paths[-1] == "/Project/2"


def test_a_session_that_stays_invalid_raises_instead_of_looping():
    class AlwaysExpired(FakeHttp):
        def request(self, method, url, **kw):
            path = url.split("apirest.php")[-1]
            self.calls.append((method, path, None))
            if path == "/initSession":
                return Resp(200, {"session_token": "tok-session-renewal-always"})
            return Resp(401, ["ERROR_SESSION_TOKEN_INVALID", "inválido"])

    http = AlwaysExpired(expire_after=None)
    glpi = client(http)
    glpi.init_session()
    with pytest.raises(GlpiError):
        glpi._request("GET", "/Project/1")
    assert [c[1] for c in http.calls].count("/initSession") == 2, "renewed once, not forever"
