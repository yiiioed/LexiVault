"""Search literature providers and acquire selected papers into a local workspace."""

import re
import tempfile
from pathlib import Path

from ..core.exceptions import StoreError
from ..integrations.arxiv import paper_family, paper_id
from ..integrations.openalex import require_key, work_id
from ..storage.local_files import digest
from ..storage.vault import user_path
from ..utils.inspect_pdf import validate_pdf


def acquisition_state(workspace, provider, identity, separate_version):
    family = paper_family(identity) if provider == "arxiv" else identity
    versions = workspace.source_versions(provider, family)
    exact = next(
        (
            doc
            for key, doc in versions
            if key == identity
            and doc["file_available"]
            and not (doc["rel_path"] or "").startswith(".lexivault/trash/")
        ),
        None,
    )
    if exact:
        return None, {"status": "already_available", "document": exact}
    exact = next((doc for key, doc in versions if key == identity), None)
    other = next(((key, doc) for key, doc in versions if key != identity), None)
    if not exact and other and not separate_version:
        return None, {"status": "version_available", "existing_version": other[0], "document": other[1]}
    return exact, None


def metadata_for(workspace, paper):
    metadata = {key: paper[key] for key in ("title", "authors", "year", "abstract")}
    try:
        doi = workspace.normalize_doi(paper["doi"])
    except StoreError:
        doi = None
    # Distinct arXiv versions can share one publication DOI. Keep both originals addressable.
    metadata["doi"] = doi if doi and not workspace.document_with_doi(doi) else None
    return metadata | {"document_type": paper.get("document_type", "preprint")}


def acquire(workspace, source, selection, provider="arxiv", key=None):
    identity = selection.id
    if provider == "arxiv":
        if paper_id(identity) != identity or paper_family(identity) == identity:
            raise StoreError("请选择有明确版本的 arXiv 检索结果。", 422)
    elif provider == "openalex" and work_id(identity) != identity:
        raise StoreError("请选择有效的 OpenAlex 检索结果。", 422)
    elif provider not in {"arxiv", "openalex"} and source.identity(identity) != identity:
        raise StoreError("请选择有效的文献检索结果。", 422)
    directory = selection.directory
    if not user_path(workspace.root, directory, True).is_dir():
        raise StoreError("目标文件夹不存在，请先创建。", 404)
    with workspace.lock:
        _, existing = acquisition_state(workspace, provider, identity, selection.separate_version)
        if existing:
            return existing

    paper = source.article(identity, key) if provider == "openalex" else source.article(identity)
    record = {"provider": provider, "external_id": identity, "url": paper["source_url"]}
    if provider == "arxiv" and paper.get("license_hint"):
        record["license_hint"] = paper["license_hint"]
    with tempfile.TemporaryDirectory(prefix="literature-") as temporary:
        path = Path(temporary) / "download.pdf"
        try:
            if provider == "openalex":
                pages, download_source = source.download(paper, path, key)
            else:
                source.download(paper, path)
                pages, download_source = validate_pdf(path), "public"
        except StoreError as error:
            with workspace.lock:
                document, existing = acquisition_state(
                    workspace, provider, identity, selection.separate_version
                )
                if existing:
                    return existing
                if not document:
                    document = workspace.create_metadata(metadata_for(workspace, paper), record)
            return {"status": "metadata_only", "document": document, "message": error.message}
        data = path.read_bytes()

    filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", paper["title"][:100]).strip(" .")
    # Include the version in the filename and avoid reserved Windows basenames.
    label = {"arxiv": "arXiv", "openalex": "OpenAlex", "crossref": "Crossref", "europepmc": "Europe PMC"}[provider]
    safe_identity = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", identity)[:100]
    filename = f"{label} {safe_identity}{(' - ' + filename) if filename else ''}.pdf"
    with workspace.lock:
        document, existing = acquisition_state(workspace, provider, identity, selection.separate_version)
        if existing:
            return existing
        sha = digest(data)
        if document and document["sha256"] and document["sha256"] != sha:
            return {
                "status": "metadata_only",
                "document": document,
                "message": "来源文件与已登记的原件内容不同，请恢复原件或手动另存新版 PDF。",
            }
        duplicate_id = workspace.document_with_hash(sha)
        result = workspace.ingest(
            data,
            filename,
            pages,
            directory=directory,
            document_id=document["id"] if document and not duplicate_id else None,
            metadata=metadata_for(workspace, paper) if not document and not duplicate_id else None,
            source_record=record,
        )
    status = "already_available" if result["duplicate"] and not result.get("restored") else "downloaded"
    return {"status": status, "document": result, "download_source": download_source}


def search_papers(
    provider, query, year_from, year_to, sort, start, limit, arxiv, openalex, credentials, user_id,
    public_sources=None,
):
    if year_from > year_to:
        raise StoreError("结束年份不能早于起始年份。", 422)
    if not query.strip():
        raise StoreError("请输入关键词、论文标题或编号。", 422)
    if provider in (public_sources or {}):
        data = public_sources[provider].search(query.strip(), year_from, year_to, sort, start, min(limit, 1000 - start))
        return {"total": data["total"], "items": [
            {name: value for name, value in paper.items() if name != "public_pdf_urls"}
            for paper in data["items"]
        ]}
    if provider == "openalex":
        if start % limit:
            raise StoreError("OpenAlex 请按整页请求结果。", 422)
        data = openalex.search(
            query.strip(),
            year_from,
            year_to,
            sort,
            start,
            limit,
            require_key(credentials.openalex_key(user_id)),
        )
        return {
            "total": data["total"],
            "items": [
                {name: value for name, value in paper.items() if name != "public_pdf_urls"}
                for paper in data["items"]
            ],
        }
    return arxiv.search(query.strip(), year_from, year_to, sort, start, min(limit, 1000 - start))
