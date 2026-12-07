from __future__ import annotations

import pytest

from api.core import site

from .helpers import make_admin, register


def test_public_site_exposes_risk_notice(client):
    risk = client.get("/api/v1/site").json()["risk"]
    assert risk == site.DEFAULTS["risk"]
    assert set(risk) == {"require_ack", "notice", "version"}


@pytest.mark.parametrize("value,field", [
    ({"require_ack": True, "notice": "", "version": 1}, "notice"),
    ({"require_ack": True, "notice": "字" * 2001, "version": 1}, "notice"),
    ({"require_ack": True, "notice": "风险正文", "version": 0}, "version"),
    ({"require_ack": True, "notice": "风险正文", "version": True}, "version"),
])
def test_admin_validates_risk_setting(client, db, value, field):
    user = register(client)
    make_admin(db, user["user"]["id"])
    r = client.put("/api/v1/admin/settings/risk", json=value, headers=user["h"])
    assert r.status_code == 400
    assert field in r.json()["error"]["fields"]
