import pytest
from fastapi.testclient import TestClient

from ..app.api.v1 import workspace as workspace_api_module
from ..app.main import create_app
from .auth_helpers import sign_in


@pytest.fixture(autouse=True)
def workspace_creation_parent(tmp_path, monkeypatch):
    """Keep new workspaces in a temporary directory without opening a desktop dialog."""
    parent = tmp_path / "test-workspaces"
    select_directory = workspace_api_module.select_workspace_directory

    def select(title):
        if title == "选择新工作空间的保存位置":
            parent.mkdir(exist_ok=True)
            return parent
        return select_directory(title)

    monkeypatch.setattr(workspace_api_module, "select_workspace_directory", select)


@pytest.fixture
def session(tmp_path):
    app = create_app(tmp_path / "配置")
    with TestClient(app) as client:
        token = client.get("/api/session").json()["token"]
        client.headers["x-lexivault-token"] = token
        sign_in(client)
        workspace = client.post("/api/workspaces", json={"name": "中文课题"}).json()
        base = f"/api/workspaces/{workspace['id']}"
        yield client, base, app, workspace
