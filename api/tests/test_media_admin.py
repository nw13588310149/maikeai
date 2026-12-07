"""媒体生成管理端接口。"""

from .helpers import make_admin
from .mk_helpers import register_merchant


def test_admin_media_config_models_and_task_list(client, db):
    user = register_merchant(client, db, "13998000101")
    make_admin(db, user["user"]["id"])
    headers = user["h"]
    current = client.get("/api/v1/admin/media", headers=headers)
    assert current.status_code == 200, current.text
    data = current.json()
    assert data["models"] and data["models"][0]["vendor_model"]
    saved = client.put(
        "/api/v1/admin/media",
        headers=headers,
        json={"video_clips_per_day": 5, "models": [{**data["models"][0], "id": "custom-one"}]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["video_clips_per_day"] == 5 and saved.json()["models_custom"] is True
    unlimited = client.put("/api/v1/admin/media", headers=headers, json={"video_clips_per_day": 0})
    assert unlimited.status_code == 200 and unlimited.json()["video_clips_per_day"] == 0
    restored = client.put("/api/v1/admin/media", headers=headers, json={"models": None})
    assert restored.status_code == 200 and restored.json()["models_custom"] is False
    tasks = client.get("/api/v1/admin/generations", headers=headers)
    assert tasks.status_code == 200 and tasks.json()["items"] == []


def test_admin_media_rejects_duplicate_model_ids(client, db):
    user = register_merchant(client, db, "13998000102")
    make_admin(db, user["user"]["id"])
    response = client.put(
        "/api/v1/admin/media",
        headers=user["h"],
        json={"models": [{"id": "same", "kind": "image"}, {"id": "same", "kind": "image"}]},
    )
    assert response.status_code == 400 and response.json()["error"]["code"] == "bad_params"
