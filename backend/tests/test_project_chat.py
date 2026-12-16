import json

import httpx
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from ..app.integrations import model_api
from .test_models import CONFIG


@pytest.fixture
def project(session):
    client, base, app, workspace = session
    root = app.state.registry.get(workspace["id"]).root
    folder = root / "文献"
    folder.mkdir()
    (folder / "Alpha.md").write_text("红星试验采用双盲设计。", encoding="utf-8")
    (folder / "Beta.md").write_text("蓝星试验采用单盲设计。", encoding="utf-8")
    (root / "外部.md").write_text("不能发送的文字", encoding="utf-8")
    state = dict(projects=[dict(id="prj", name="实验", kind="folder", path="文献")],
                 conversations=[dict(id="chat", title="对比", messages=[])], chatProjects={"chat": "prj"})
    assert client.put(base + "/assistant", json=dict(expected_version=0, state=state)).is_success
    endpoint = "/api/models/project-chat/" + workspace["id"] + "/chat"
    return client, base, folder, endpoint


def configure(client, **overrides):
    provider = client.post("/api/models/providers", json=CONFIG | overrides).json()["providers"][0]
    return provider["models"][0]["id"]


def ask(client, endpoint, model, text):
    return client.post(endpoint, json=dict(id=model, messages=[dict(role="user", text=text)]))


def test_named_sources_are_scoped_traceable_and_persisted(project, monkeypatch):
    client, base, folder, endpoint = project
    model = configure(client)

    async def answer(*args, evidence, file_ids):
        assert "双盲设计" in evidence and "单盲设计" in evidence
        assert "不能发送" not in evidence and not file_ids
        yield "设计不同。[1] [2]"

    monkeypatch.setattr(model_api, "chat", answer)
    result = ask(client, endpoint, model, "比较 Alpha 和 Beta 的研究方法")
    frames = [json.loads(line) for line in result.iter_lines()]
    refs = frames[0]["sources"]
    assert {r["path"] for r in refs} == {"文献/Alpha.md", "文献/Beta.md"}
    assert frames[-1]["done"]
    snapshot = client.get(base + "/assistant").json()
    state = snapshot["state"]
    state["conversations"][0]["messages"] = [dict(id="a", role="assistant", text=frames[1]["text"])]
    state["projectSources"] = {"a": refs}
    assert client.put(base + "/assistant", json=dict(expected_version=snapshot["version"], state=state)).is_success
    source = base + "/assistant/sources/a/0"
    assert client.get(source).json() == {"document": None}
    target = folder.parent / refs[0]["path"]
    target.write_text("updated", encoding="utf-8")
    assert client.get(source).json() == {"changed": True}
    target.unlink()
    assert client.get(source).json() == {"missing": True}


def test_ambiguous_or_missing_names_do_not_send_other_files(project, monkeypatch):
    client, _, folder, endpoint = project
    model = configure(client)
    sub = folder / "一组"
    sub.mkdir()
    (sub / "Alpha.md").write_text("指定的版本", encoding="utf-8")
    for question in ["比较《Alpha》和《Beta》", "比较 Beta.md 和 Missing.pdf", "比较 Beta 和 Missing", "读《外部》"]:
        assert ask(client, endpoint, model, question).status_code == 422

    async def answer(*args, evidence, file_ids):
        assert "指定的版本" in evidence and "双盲设计" not in evidence
        yield "收到 [1]"

    monkeypatch.setattr(model_api, "chat", answer)
    assert ask(client, endpoint, model, "看一下文献/一组/Alpha.md").is_success


def test_native_pdf_is_uploaded_and_referenced(project, monkeypatch):
    client, _, folder, endpoint = project
    model = configure(client, base_url="https://api.deepseek.com/v1", models=[{"model_id": "deepseek-flash"}])
    pdf = b"%PDF-1.4\nProject test fixture"
    (folder / "Delta.pdf").write_bytes(pdf)
    requests = []

    async def respond(self, request):
        requests.append(request.url.path)
        data = await request.aread()
        if request.url.path == "/files":
            assert data.index(b"rich_layout_recognition") < data.index(pdf)
            return httpx.Response(200, json={"id": "file-api-demo"})
        content = json.loads(data)["messages"][-1]["content"]
        assert {"type": "file", "file_id": "file-api-demo"} in content
        assert "Delta.pdf" in content[-1]["text"]
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"来源 [1:p1]"}}]}\n\ndata: [DONE]\n\n')

    monkeypatch.setattr(model_api, "public_addresses", lambda _: ["1.1.1.1"])
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    for _ in range(2):
        frames = [json.loads(line) for line in ask(client, endpoint, model, "看一下Delta.pdf").iter_lines()]
        assert frames[0]["sources"][0]["original"] and frames[-1]["done"]
    assert requests == ["/files", "/v1/chat/completions", "/v1/chat/completions"]


def test_folder_search_and_pdf_text_fallback(project, monkeypatch):
    client, _, folder, endpoint = project
    model = configure(client)
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    page = writer.add_blank_page(200, 200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    contents = DecodedStreamObject()
    contents.set_data(b"BT /F1 10 Tf 20 20 Td (Photometry result 42) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(contents)
    writer.add_metadata({"/Title": "Observations of Distant Stars"})
    writer.write(folder / "Gamma.pdf")

    async def answer(*args, evidence, file_ids):
        assert "Photometry result 42" in evidence and "试验" not in evidence and not file_ids
        yield "42 [1]"

    monkeypatch.setattr(model_api, "chat", answer)
    for question in ["Photometry", "总结 Gamma.pdf", "总结《Observations of Distant Stars》"]:
        result = ask(client, endpoint, model, question)
        refs = json.loads(next(result.iter_lines()))["sources"]
        assert [(r["path"], r["page"]) for r in refs] == [("文献/Gamma.pdf", 2)]


def test_folder_paper_names_and_note_contents(project, monkeypatch):
    client, _, folder, endpoint = project
    writer = PdfWriter()
    writer.add_blank_page(200, 200)
    writer.add_metadata({"/Title": "Network Measurements"})
    writer.write(folder / "identifier.pdf")
    model = configure(client)

    async def answer(*args, evidence, file_ids):
        assert "Network Measurements" in evidence and "identifier.pdf" in evidence
        assert "红星试验采用双盲设计" in evidence and "蓝星试验采用单盲设计" in evidence
        assert "不能发送的文字" not in evidence and not file_ids
        yield "已读取目录和笔记。"

    monkeypatch.setattr(model_api, "chat", answer)
    response = ask(client, endpoint, model, "帮我看下我文件夹里的论文名字和我的笔记写了些什么")
    frames = [json.loads(line) for line in response.iter_lines()]
    assert len(frames[0]["sources"]) == 3 and frames[-1]["done"]
