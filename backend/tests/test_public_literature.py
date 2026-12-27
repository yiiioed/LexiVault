"""Offline provider fixtures; no real accounts, papers or network writes."""

from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient

from ..app.core.exceptions import StoreError
from ..app.integrations import public_literature as sources
from ..app.main import create_app
from .auth_helpers import sign_in
from .test_discovery import pdf_bytes


def crossref_record(doi="10.1234/example"):
    return {"DOI": doi, "title": ["A <i>real</i> title"], "published": {"date-parts": [[2024, 2]]},
            "author": [{"given": "Ada", "family": "Lovelace"}],
            "abstract": "<jats:p>Abstract &amp; findings</jats:p>", "type": "journal-article",
            # A TDM link or license does not prove downloadable open access.
            "link": [{"URL": "https://publisher.example/paper.pdf", "content-type": "application/pdf"}],
            "license": [{"URL": "https://creativecommons.org/licenses/by/4.0/"}]}


def epmc_record(identity="1234", pdf=True):
    return {"id": identity, "source": "MED", "title": "Life sciences paper", "pubYear": "2024",
            "authorList": {"author": [{"fullName": "An Author"}]}, "doi": "10.1234/epmc" + identity,
            "abstractText": "<p>A searchable abstract.</p>", "isOpenAccess": "Y",
            "fullTextUrlList": {"fullTextUrl": [
                {"availabilityCode": "S", "documentStyle": "pdf", "url": "https://paid.example/p.pdf"},
                {"availabilityCode": "OA", "documentStyle": "html", "url": "https://open.example/article"},
                *([{"availabilityCode": "OA", "documentStyle": "pdf", "url": "https://open.example/p.pdf"}] if pdf else []),
                {"availabilityCode": "OA", "documentStyle": "pdf", "url": "http://unsafe.example/p.pdf"},
            ]}}


def test_crossref_normalization_and_exact_lookup_year_bounds(monkeypatch):
    calls = []

    def api(self, path, params):
        calls.append((path, params))
        if path.startswith("/works/"):
            return {"message": crossref_record()}
        return {"message": {"items": [crossref_record(), {}], "total-results": 20}}

    monkeypatch.setattr(sources.Crossref, "_json", api)
    source = sources.Crossref()
    result = source.search("a title", 2020, 2025, "oldest", 10, 10)
    assert result["total"] == 20 and len(result["items"]) == 1
    assert calls[-1][1]["offset"] == 10 and calls[-1][1]["order"] == "asc"
    assert "until-pub-date:2025-12-31" in calls[-1][1]["filter"]
    paper = result["items"][0]
    assert paper["title"] == "A real title" and paper["authors"] == ["Ada Lovelace"]
    assert paper["abstract"] == "Abstract & findings" and not paper["pdf_available"]
    assert not paper["is_oa"]
    assert source.search("https://doi.org/10.1234/example", 2025, 2026, "relevance", 0, 10)["total"] == 0
    assert source.search("10.1234/example", 2024, 2024, "relevance", 0, 10)["total"] == 1
    assert source.search("10.1234/example", 2024, 2024, "relevance", 10, 10)["items"] == []


def test_europepmc_cursor_paging_sort_and_open_pdf_evidence(monkeypatch):
    calls = []

    def api(self, path, params):
        calls.append(dict(params))
        base = 10 if params["cursorMark"] == "next" else 0
        return {"hitCount": 40, "nextCursorMark": "next", "resultList": {
            "result": [epmc_record(str(base + i)) for i in range(params["pageSize"])]}}

    monkeypatch.setattr(sources.EuropePMC, "_json", api)
    source = sources.EuropePMC()
    first = source.search("cancer", 2020, 2025, "oldest", 0, 10)
    second = source.search("cancer", 2020, 2025, "oldest", 10, 10)
    assert first["items"][0]["id"] == "MED:0" and second["items"][0]["id"] == "MED:10"
    assert calls[1]["cursorMark"] == "next" and calls[1]["pageSize"] == 10
    assert calls[0]["sort"] == "FIRST_PDATE_D asc"
    assert "FIRST_PDATE:[2020-01-01 TO 2025-12-31]" in calls[0]["query"]
    random = source.search("other query", 2020, 2025, "newest", 20, 10)
    assert calls[-1]["pageSize"] == 30 and random["items"][0]["id"] == "MED:20"
    assert first["items"][0]["public_pdf_urls"] == ["https://open.example/p.pdf"]
    no_pdf = sources.parse_europepmc(epmc_record(pdf=False))
    assert no_pdf["is_oa"] and not no_pdf["pdf_available"]
    assert sources.parse_europepmc(epmc_record() | {"firstPublicationDate": "2023-12-31"})["year"] == 2023
    assert source.article("MED:0")["id"] == "MED:0"
    assert sources.EuropePMC.identity("MED:../../secret") is None


@pytest.mark.parametrize("provider", ["crossref", "europepmc"])
def test_keyless_sources_search_acquire_retry_and_authentication(tmp_path, monkeypatch, provider):
    cls = sources.Crossref if provider == "crossref" else sources.EuropePMC
    paper = sources.parse_crossref(crossref_record()) if provider == "crossref" else sources.parse_europepmc(epmc_record())
    monkeypatch.setattr(cls, "search", lambda *args: {"total": 1, "items": [paper]})
    monkeypatch.setattr(cls, "article", lambda *args: paper)
    calls = []

    def download(url, target):
        calls.append(url)
        target.write_bytes(pdf_bytes(1))

    monkeypatch.setattr(sources, "download_pdf", download)
    app = create_app(tmp_path / "config")
    with TestClient(app) as client:
        url = f"/api/discovery/{provider}/search"
        assert client.get(url, params={"query": "paper"}).status_code == 401
        user = sign_in(client)
        workspace = app.state.registry.create(tmp_path, "Test papers", user["id"])
        results = client.get(url, params={"query": "paper"})
        assert results.status_code == 200
        assert "public_pdf_urls" not in results.json()["items"][0]
        assert client.get(url, params={"query": "   "}).status_code == 422
        assert client.get(url, params={"query": "paper", "year_from": 2025, "year_to": 2024}).status_code == 422
        endpoint = f"/api/workspaces/{workspace.id}/discovery/{provider}/acquire"
        assert client.post(endpoint, json={"id": "../../private"}).status_code == 422
        assert client.post(endpoint, json={"id": paper["id"], "directory": "../outside"}).status_code in {403, 422}
        result = client.post(endpoint, json={"id": paper["id"]})
        assert result.status_code == 200, result.text
        data = result.json()
        if provider == "crossref":
            assert data["status"] == "metadata_only" and not calls
            assert not data["document"]["file_available"]
            assert client.post(endpoint, json={"id": paper["id"]}).json()["document"]["id"] == data["document"]["id"]
        else:
            assert data["status"] == "downloaded" and calls == ["https://open.example/p.pdf"]
            assert (workspace.root / data["document"]["rel_path"]).read_bytes() == pdf_bytes(1)
            assert ":" not in data["document"]["filename"]
            assert client.post(endpoint, json={"id": paper["id"]}).json()["status"] == "already_available"
            assert len(calls) == 1


def test_public_api_errors_are_bounded_cached_and_rate_limited(monkeypatch):
    source = sources.Crossref()
    source.next_request = 0

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            return b'{"message":{}}'

    calls = []
    monkeypatch.setattr(source.opener, "open", lambda *a, **kw: calls.append(a[0]) or Response())
    source._json("/works", {"query": "x"})
    source._json("/works", {"query": "x"})
    assert len(calls) == 1

    def limited(*args, **kwargs):
        raise HTTPError("https://api.crossref.org/works", 429, "limited", {"Retry-After": "30"}, None)

    source.next_request = 0
    monkeypatch.setattr(source.opener, "open", limited)
    with pytest.raises(StoreError) as error:
        source._json("/works", {"query": "new"})
    assert error.value.status == 429 and error.value.details["retry_after"] == 30
    with pytest.raises(StoreError) as error:
        source._json("/works", {"query": "another"})
    assert error.value.status == 429


def test_europepmc_rejected_pdf_keeps_metadata_and_retry_fills_same_document(tmp_path, monkeypatch):
    paper = sources.parse_europepmc(epmc_record())
    monkeypatch.setattr(sources.EuropePMC, "article", lambda *args: paper)
    fail = True

    def download(url, target):
        if fail:
            raise StoreError("全文来源拒绝了本次请求。", 403)
        target.write_bytes(pdf_bytes(1))

    monkeypatch.setattr(sources, "download_pdf", download)
    app = create_app(tmp_path / "config")
    with TestClient(app) as client:
        user = sign_in(client)
        space = app.state.registry.create(tmp_path, "Retry", user["id"])
        endpoint = f"/api/workspaces/{space.id}/discovery/europepmc/acquire"
        first = client.post(endpoint, json={"id": paper["id"]}).json()
        assert first["status"] == "metadata_only"
        assert first["message"] == "全文来源拒绝了本次请求。"
        assert not first["document"]["file_available"]
        assert not list(space.root.glob("*.pdf"))
        fail = False
        retry = client.post(endpoint, json={"id": paper["id"]}).json()
        assert retry["status"] == "downloaded"
        assert retry["document"]["id"] == first["document"]["id"]


@pytest.mark.parametrize("source_type", [sources.Crossref, sources.EuropePMC])
def test_malformed_provider_results_return_a_readable_error(source_type, monkeypatch):
    source = source_type()
    monkeypatch.setattr(source, "_json", lambda *args: {"message": []})
    with pytest.raises(StoreError) as error:
        source.search("a title", 1900, 2100, "relevance", 0, 10)
    assert error.value.status == 502


def test_optional_metadata_with_wrong_types_does_not_break_valid_records():
    crossref = sources.parse_crossref(crossref_record() | {"published": "invalid", "author": 42})
    assert crossref["authors"] == [] and crossref["year"] is None
    epmc = sources.parse_europepmc(epmc_record() | {"authorList": [], "fullTextUrlList": [], "keywordList": False})
    assert epmc["authors"] == [] and epmc["public_pdf_urls"] == []
