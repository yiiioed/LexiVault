import json
import sqlite3

import httpx

from ..app.integrations import model_api
from .auth_helpers import sign_in

URL = "/api/models"
KEY = "sk-example-only-for-tests"
CONFIG = dict(name="测试提供商", base_url="https://models.example.net/v1", api_key=KEY,
              models=[{"model_id": "example-chat"}, {"model_id": "other", "enabled": False}])


def test_private_models_and_selection(session):
    client, _, app, _ = session
    result = client.post(URL + "/providers", json=CONFIG)
    assert result.status_code == 200, result.text
    assert KEY not in result.text
    provider = result.json()["providers"][0]
    model, disabled = provider["models"]
    with sqlite3.connect(app.state.accounts.path) as db:
        assert KEY not in str(db.execute("SELECT ciphertext FROM model_providers").fetchone())
    assert client.put(URL + "/selection", json={"id": disabled["id"]}).status_code == 409
    assert client.put(URL + "/selection", json={"id": model["id"]}).json()["selected"] == model["id"]
    update = dict(CONFIG, api_key=None, provider_id=provider["id"], version=provider["version"])
    changed = dict(update, base_url="https://other.example.org")
    assert client.post(URL + "/providers", json=changed).status_code == 422
    sign_in(client, "other@example.org")
    assert client.get(URL).json() == {"providers": [], "selected": None}
    assert client.put(URL + "/selection", json={"id": model["id"]}).status_code == 409
    assert client.post(URL + "/providers", json=update).status_code == 404
    assert client.delete(URL + "/providers/" + provider["id"] + "?version=1").status_code == 409
    sign_in(client)
    assert client.get(URL).json()["selected"] == model["id"]
    result = client.post(URL + "/providers", json=dict(update, enabled=False)).json()
    assert result["selected"] is None
    assert client.post(URL + "/providers", json=update).status_code == 409
    assert client.delete(URL + "/providers/" + provider["id"] + "?version=2").json()["providers"] == []


def test_model_discovery_stream_and_history(session, monkeypatch):
    client, base, _, _ = session
    requests = []

    async def respond(self, request):
        assert request.headers["authorization"] == "Bearer " + KEY
        assert request.headers["host"] == request.extensions["sni_hostname"] == "models.example.net"
        assert request.url.host == "1.1.1.1"
        requests.append(request.url.path)
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "example-chat"}]})
        assert json.loads(request.content) == {
            "messages": [{"role": "user", "content": "测试"}], "stream": True, "model": "example-chat"
        }
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"回答"}}]}\n\ndata: [DONE]\n\n')

    monkeypatch.setattr(model_api, "public_addresses", lambda host: ["1.1.1.1"])
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    provider = client.post(URL + "/providers", json=CONFIG).json()["providers"][0]
    connection = dict(provider_id=provider["id"], base_url=provider["base_url"])
    assert client.post(URL + "/discover", json=connection).json() == {"models": ["example-chat"]}
    message = {"role": "user", "text": "测试"}
    chat = {"id": provider["models"][0]["id"], "messages": [message]}
    result = client.post(URL + "/chat", json=chat)
    assert [json.loads(line) for line in result.iter_lines()] == [{"text": "回答"}, {"done": True}]
    assert requests == ["/v1/models", "/v1/chat/completions"]
    reply = dict(id="answer", role="assistant", text="回答", model="测试提供商 · example-chat")
    state = {"conversations": [dict(id="chat", title="测试", messages=[dict(message, id="q"), reply])]}
    assert client.put(base + "/assistant", json={"expected_version": 0, "state": state}).is_success
    assert client.get(base + "/assistant").json()["state"]["conversations"][0]["messages"][1]["model"] == reply["model"]


def test_connection_rejects_private_targets_and_redacts_errors(session, monkeypatch):
    client, *_ = session
    for url in ("http://example.net", "https://user@a.net", "https://example.net/v1?key=abc"):
        result = client.post(URL + "/discover", json=dict(base_url=url, api_key=KEY))
        assert result.status_code == 422 and KEY not in result.text
    result = client.post(URL + "/discover", json=dict(base_url="https://127.0.0.1", api_key=KEY))
    assert result.status_code == 422
    result = client.post(URL + "/providers", json=dict(CONFIG, models=[{"model_id": "bad id"}]))
    assert result.status_code == 422 and KEY not in result.text

    async def denied(self, request):
        return httpx.Response(401, text=KEY)

    monkeypatch.setattr(model_api, "public_addresses", lambda host: ["1.1.1.1"])
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", denied)
    result = client.post(URL + "/discover", json=CONFIG)
    assert result.status_code == 502 and KEY not in result.text
