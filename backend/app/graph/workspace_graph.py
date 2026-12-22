"""Build a workspace-scoped theme graph from the workspace PDFs and the shipped vocabulary.

Real workspace graphs replace the demo fixture: papers come from the PDF files in the
selected workspace (flat directory), keywords come from ``research_vocabulary.db``
automatic matches inside the extracted abstract region, and evidence keeps the exact
quote and character offset so the reader can jump back to the source text.

Keyword reduction (first pass of tuning):
* concepts whose normalized names collide are merged into one topic (source priority
  mesh > chebi > unesco > openalex picks the representative record);
* single-word topics are kept only when they come from a controlled vocabulary
  (mesh/chebi/unesco) and appear in at most 3 papers;
* each paper keeps at most 12 topics ranked by specificity (multi-word, rare, controlled,
  longer name).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

from .store import dump, now

EXCERPT_CHARS = 2200
TOP_PER_PAPER = 12
BUILD_VERSION = '2'
CONTROLLED_SOURCES = {"mesh", "chebi", "unesco"}
SOURCE_PRIORITY = {"mesh": 0, "chebi": 1, "unesco": 2, "openalex": 3}
SINGLE_WORD_MAX_DF = 3


def _abstract_excerpt(pages: list[str]) -> str:
    """Take the explicit abstract region from the first two pages.

    If no Abstract heading exists the paper gets no automatic topics (conservative:
    never match titles, affiliations, running headers or reference lists).
    """
    text = re.sub(r"\s+", " ", " ".join(pages[:2])).strip()
    if not text:
        return ""
    found = re.search(r"(?i)\babstract\b", text)
    if not found:
        return ""
    segment = text[found.end(): found.end() + EXCERPT_CHARS]
    stop = re.search(r"(?i)\b(introduction|keywords?|1\.?\s*introduction|background)\b", segment)
    if stop and stop.start() > 120:
        segment = segment[: stop.start()]
    return segment.strip()


def _pdf_pages(path: Path) -> list[str]:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(str(path))
    try:
        pages = []
        for index in range(len(document)):
            try:
                page = document[index]
                textpage = page.get_textpage()
                try:
                    pages.append(textpage.get_text_range() or "")
                finally:
                    textpage.close()
                    page.close()
            except Exception:
                pages.append("")
        return pages
    finally:
        document.close()


def _vocabulary(vocab_path: Path):
    """Return (terms -> concept ids, concepts metadata, 4-char buckets) from the read-only vocabulary."""
    conn = sqlite3.connect("file:" + str(Path(vocab_path).resolve()).replace("\\", "/") + "?mode=ro", uri=True)
    try:
        terms: dict[str, set[str]] = {}
        for keyword_id, text in conn.execute(
            "select keyword_id, text from expressions where status in ('preferred','source_asserted')"
        ):
            normalized = " ".join(str(text).lower().split())
            if len(normalized) >= 3:
                terms.setdefault(normalized, set()).add(keyword_id)
        concepts = {}
        for cid, name, definition, domains, source, external_id in conn.execute(
            "select id, name, definition, domains, source, external_id from concepts where source != 'unesco'"
        ):
            try:
                domain_list = json.loads(domains) if domains else []
            except ValueError:
                domain_list = []
            concepts[cid] = {
                "name": name,
                "definition": definition or "",
                "domains": domain_list,
                "source": source or "",
                "external_id": external_id or "",
            }
        return terms, concepts
    finally:
        conn.close()


def _ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _find_hits(lower_text: str, buckets: dict[str, list[str]]) -> dict[str, int]:
    hits: dict[str, int] = {}
    size = len(lower_text)
    for start in range(size - 2):
        candidates = buckets.get(lower_text[start:start + 4])
        if not candidates:
            continue
        for term in candidates:
            end = start + len(term)
            if end > size or not lower_text.startswith(term, start):
                continue
            if start and _ascii_alnum(term[0]) and _ascii_alnum(lower_text[start - 1]):
                continue
            if end < size and _ascii_alnum(term[-1]) and _ascii_alnum(lower_text[end]):
                continue
            if term not in hits:
                hits[term] = start
    return hits


def _workspace_signature(pdfs: list[Path]) -> str:
    parts = []
    for path in pdfs:
        stat = path.stat()
        parts.append(f"{path.name}|{stat.st_size}|{stat.st_mtime_ns}")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _norm(value: str) -> str:
    return " ".join(str(value).lower().split())


def build_workspace_graph(store, vocabulary, owner: str, root) -> dict:
    """Ensure the workspace store holds a graph matching the current PDF set."""
    root = Path(root)
    pdfs = sorted(path for path in root.glob("*.pdf") if path.is_file())
    signature = _workspace_signature(pdfs)
    store.ensure_workspace(owner, str(root))

    with store.transaction(owner) as db:
        stored = db.execute("SELECT value FROM workspace_meta WHERE key='signature'").fetchone()
        builder = db.execute("SELECT value FROM workspace_meta WHERE key='builder'").fetchone()
        paper_count = db.execute("SELECT count(*) FROM papers").fetchone()[0]
    if stored and stored[0] == signature and builder and builder[0] == BUILD_VERSION and paper_count:
        return {"rebuilt": False, "papers": paper_count, "signature": signature}

    terms, concepts = _vocabulary(vocabulary.path)
    buckets: dict[str, list[str]] = {}
    for term in terms:
        buckets.setdefault(term[:4], []).append(term)

    papers = []
    paper_hits: list[dict[str, tuple[str, int, str]]] = []
    group_concepts: dict[str, set[str]] = {}

    for index, path in enumerate(pdfs):
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        version = digest[:16]
        paper_id = "p_" + digest[:12]
        try:
            pages = _pdf_pages(path)
        except Exception:
            pages = []
        abstract = _abstract_excerpt(pages)

        # group -> (term, position, quote); concepts sharing a normalized name merge here
        matched: dict[str, tuple[str, int, str]] = {}
        if abstract:
            lower = abstract.lower()
            aligned = len(lower) == len(abstract)
            for term, position in _find_hits(lower, buckets).items():
                source_text = abstract if aligned else lower
                quote = source_text[position: position + len(term)]
                for cid in terms[term]:
                    meta = concepts.get(cid)
                    if not meta:
                        continue
                    group = _norm(meta["name"])
                    if group in matched:
                        continue
                    matched[group] = (term, position, quote)
                    group_concepts.setdefault(group, set()).add(cid)

        year_match = re.search(r"(?:19|20)\d{2}", path.stem)
        papers.append({
            "id": paper_id,
            "name": path.stem,
            "type": "paper",
            "valid": True,
            "author": "（PDF 提取）",
            "year": year_match.group(0) if year_match else "",
            "version": version,
            "pages": pages,
            "abstract": abstract,
            "x": 720 + (index % 4) * 58,
            "y": 70 + (index // 4) * 72,
        })
        paper_hits.append(matched)

    # representative concept per normalized name (source priority, then id)
    reps: dict[str, dict] = {}
    for group, cids in group_concepts.items():
        representative = min(
            cids,
            key=lambda c: (SOURCE_PRIORITY.get(concepts[c].get("source", ""), 9), c),
        )
        reps[group] = {"concept_id": representative, **concepts[representative]}

    df = {}
    for group in reps:
        df[group] = sum(1 for hits in paper_hits if group in hits)

    def allowed(group: str) -> bool:
        meta = reps[group]
        if " " in meta["name"]:
            return True
        return meta.get("source") in CONTROLLED_SOURCES and df[group] <= SINGLE_WORD_MAX_DF

    def score(group: str) -> float:
        meta = reps[group]
        name = meta["name"]
        return (
            (2.0 if " " in name else 0.0)
            + (1.5 if df[group] == 1 else 0.0)
            + (0.5 if meta.get("source") in CONTROLLED_SOURCES else 0.0)
            + len(name) / 12.0
        )

    keywords: dict[str, dict] = {}
    links = []
    kept_groups: set[str] = set()
    for paper, hits in zip(papers, paper_hits):
        candidates = [group for group in hits if allowed(group)]
        top = sorted(candidates, key=lambda g: (-score(g), reps[g]["name"].lower()))[:TOP_PER_PAPER]
        for group in top:
            kept_groups.add(group)
            meta = reps[group]
            cid = meta["concept_id"]
            if cid not in keywords:
                position_index = len(keywords)
                keywords[cid] = {
                    "id": cid,
                    "name": meta["name"],
                    "type": "keyword",
                    "origin": "system",
                    "definition": meta.get("definition", ""),
                    "domains": meta.get("domains", []),
                    "source": meta.get("source", ""),
                    "external_id": meta.get("external_id", ""),
                    "aliases": [],
                    "pinned": False,
                    "enabled": False,
                    "deleted": False,
                    "x": 70 + (position_index % 12) * 62,
                    "y": 60 + (position_index // 12) * 56,
                }
            term, position, quote = hits[group]
            relation_id = "e_" + hashlib.sha1((paper["id"] + "|" + cid).encode()).hexdigest()[:16]
            links.append({
                "id": relation_id,
                "paper": paper["id"],
                "keyword": cid,
                "evidence": [{
                    "kind": "auto",
                    "text": quote,
                    "version": paper["version"],
                    "offset": position,
                    "page": 1,
                    "abstract": False,
                }],
            })

    with store.transaction(owner, True) as db:
        for table in (
            "keyword_evidence", "paper_keywords", "graph_preferences", "personal_keywords",
            "keyword_aliases", "keyword_match_rules", "workspace_keywords", "abstracts",
            "paper_files", "file_versions", "papers", "operation_history",
        ):
            db.execute("DELETE FROM " + table)
        for paper in papers:
            payload = {k: v for k, v in paper.items()}
            db.execute("INSERT INTO papers VALUES(?,?,?)", (paper["id"], dump(payload), 1))
            db.execute(
                "INSERT INTO abstracts VALUES(?,?,?,?)",
                (paper["id"], paper["version"], paper.get("abstract", ""), "workspace_pdf"),
            )
        for cid, payload in keywords.items():
            db.execute("INSERT INTO workspace_keywords VALUES(?,?)", (cid, dump(payload)))
        for link in links:
            db.execute(
                "INSERT INTO paper_keywords VALUES(?,?,?,?,?)",
                (link["id"], link["paper"], link["keyword"], "system", 0),
            )
            for evidence in link["evidence"]:
                eid = hashlib.sha256((link["id"] + dump(evidence)).encode()).hexdigest()
                db.execute(
                    "INSERT INTO keyword_evidence VALUES(?,?,?,?,?)",
                    (eid, link["id"], evidence["kind"], evidence["version"], dump(evidence)),
                )
        db.execute("INSERT OR REPLACE INTO workspace_meta VALUES('mode','workspace')")
        db.execute("INSERT OR REPLACE INTO workspace_meta VALUES('builder',?)", (BUILD_VERSION,))
        db.execute("INSERT OR REPLACE INTO workspace_meta VALUES('signature',?)", (signature,))
        db.execute("INSERT OR REPLACE INTO workspace_meta VALUES('built_at',?)", (now(),))
        db.execute(
            "UPDATE library_source SET path=?, scenario='normal', last_success_at=?, revision=revision+1 WHERE id=1",
            (str(root), now()),
        )

    return {
        "rebuilt": True,
        "papers": len(papers),
        "keywords": len(keywords),
        "links": len(links),
        "candidates": len(reps),
        "signature": signature,
    }
