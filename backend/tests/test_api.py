import json
import os
import tempfile
from datetime import timedelta
from pathlib import Path

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient

# 在导入数据库模块前指定独立库，运行测试不连接开发库或真实模型服务。
test_dir = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = f"sqlite:///{Path(test_dir.name) / 'test.db'}"
os.environ["LLM_BASE_URL"] = ""
os.environ["ADMIN_PASSWORD"] = "test-only-password"

from app.main import app
from app.models import now_cn
from app.seed import seed

API = "/api/v1"


def sign_in(client, name, register=False):
    data = {"username": name, "password": "test-only-password"}
    if register:
        assert client.post(API + "/auth/register", json=data).status_code == 201
    response = client.post(API + "/auth/login", json=data)
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["access_token"]}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as session:
        seed()
        seed()
        yield session


def test_auth_and_permissions(client):
    assert client.get(API + "/health").json() == {"status": "ok"}
    assert client.get(API + "/notices").status_code == 401
    headers = sign_in(client, "auth_user", True)
    assert client.get(API + "/auth/me", headers=headers).json()["is_admin"] is False
    res = client.post(API + "/notices", headers=headers, json={})
    assert res.status_code == 403
    assert client.post(API + "/auth/logout", headers=headers).status_code == 204
    assert client.get(API + "/auth/me", headers=headers).status_code == 401


def test_find_notices_and_ask(client):
    headers = sign_in(client, "quiz_user", True)
    data = client.get(API + "/notices", params={"category": "竞赛", "sort": "deadline",
                      "page_size": 1}, headers=headers).json()
    assert data["total"] == 2 and len(data["items"]) == 1
    found = client.post(API + "/assistant/chat", headers=headers, json={"message": "最近有哪些竞赛？"}).json()
    assert len(found["notices"]) == 2
    math_id = next(n["id"] for n in found["notices"] if "建模" in n["title"])
    for q, phrase in [("我们两人能参加吗？", "还需 1 人"), ("准备材料", "队伍登记表"),
                      ("怎么报名", "队长"), ("加入待办", "确认")]:
        result = client.post(API + "/assistant/chat", headers=headers,
                             json={"message": q, "notice_id": math_id}).json()
        assert phrase in result["reply"]
    assert not client.get(API + "/tasks", headers=headers).json()


def test_personal_state_across_devices(client):
    pc = sign_in(client, "team_a", True)
    mobile = sign_in(client, "team_a")
    other = sign_in(client, "team_b", True)
    item = client.get(API + "/notices?q=计算机设计", headers=pc).json()["items"][0]
    body = {"notice_id": item["id"]}
    task = client.post(API + "/tasks", json=body, headers=pc).json()
    assert client.post(API + "/tasks", json=body, headers=mobile).json() == task
    url = API + "/tasks/" + str(task["id"])
    assert not client.get(API + "/tasks", headers=other).json()
    update = {"version": task["version"], "checked": [1, 0, 1], "done": True}
    assert client.patch(url, json=update, headers=other).status_code == 404
    assert client.patch(url, json=dict(update, checked=[99]), headers=pc).status_code == 422
    changed = client.patch(url, json=update, headers=mobile).json()
    assert changed["checked"] == [0, 1] and changed["done"]
    assert client.get(API + "/tasks", headers=pc).json()[0] == changed
    assert client.patch(url, json=update, headers=pc).status_code == 409
    assert client.delete(url, params={"version": task["version"]}, headers=pc).status_code == 409
    assert client.delete(url, params={"version": changed["version"]}, headers=pc).status_code == 204
    bookmark = API + "/favorites/" + str(item["id"])
    for _ in range(2):
        assert client.put(bookmark, headers=pc).status_code == 204
    assert client.get(API + "/favorites", headers=mobile).json() == [item]
    assert not client.get(API + "/favorites", headers=other).json()
    assert client.delete(bookmark, headers=mobile).status_code == 204


def test_import_deadline_and_pdf(client):
    headers = sign_in(client, "admin")
    pdf = API + "/notices/parse-pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((50, 70), "Notice for campus")
        files = {"file": ("notice.pdf", doc.tobytes(), "application/pdf")}
        assert client.post(pdf, headers=headers, files=files).json() == {"text": "Notice for campus", "pages": 1}
    assert client.post(pdf, headers=headers, files={"file": ("x.pdf", b"bad")}).status_code == 415
    past = now_cn() - timedelta(days=10)
    body = {"title": "模拟过期活动", "category": "活动", "department": "学院",
            "content": "活动说明", "deadline": past.isoformat(), "requirements": "不限", "method": "线下"}
    result = client.post(API + "/notices", headers=headers, json=body)
    assert result.status_code == 201
    notice_id = result.json()["id"]
    params = {"deadline_from": past.date(), "deadline_to": past.date()}
    assert client.get(API + "/notices", headers=headers, params=params).json()["total"] == 1
    assert client.get(API + "/notices", headers=headers, params=dict(params, open_only=True)).json()["total"] == 0
    assert client.post(API + "/tasks", headers=headers, json={"notice_id": notice_id}).status_code == 409


def test_tool_call_and_offline_fallback(client, monkeypatch):
    headers = sign_in(client, "model_test", True)
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "stub")
    monkeypatch.setenv("LLM_API_KEY", "stub")

    def fake_model(url, **kwargs):
        call = {"name": "query_notices", "arguments": json.dumps({"intent": "materials", "keyword": "建模"})}
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"tool_calls": [{"function": call}]}}]})

    def offline(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "post", fake_model)
    data = {"message": "数学建模要什么材料"}
    result = client.post(API + "/assistant/chat", headers=headers, json=data).json()
    assert result["engine"] == "llm" and "队伍登记表" in result["reply"]
    monkeypatch.setattr(httpx, "post", offline)
    fallback = client.post(API + "/assistant/chat", headers=headers, json=data).json()
    assert fallback["engine"] == "rules" and fallback["reply"] == result["reply"]


def test_published_schema_matches_application():
    spec = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"
    assert json.loads(spec.read_text(encoding="utf-8")) == app.openapi()
