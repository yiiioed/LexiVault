"""Keyless Crossref metadata and Europe PMC open-literature adapters.

No third-party client code is vendored. Metadata links are not download permission.
"""

import json
import re
import threading
import time
from collections import OrderedDict
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ..core.exceptions import StoreError
from .openalex import doi_from
from .public_pdf import download_pdf, https_url


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain(value, limit=25000):
    if not isinstance(value, str):
        return ""
    parser = _Text()
    parser.feed(value[:100000])
    return " ".join(" ".join(parser.parts).split())[:limit]


def mapping(value):
    return value if isinstance(value, dict) else {}


def entries(value):
    return value if isinstance(value, list) else []


class _Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target, origin = https_url(newurl), https_url(req.full_url)
        if not target or target.netloc.lower() != origin.netloc.lower():
            raise StoreError("文献接口返回了异常跳转。", 502)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class PublicJSON:
    """Bounded metadata responses, short cache, serialized calls and 429 cooldown."""

    def __init__(self):
        self.opener = build_opener(_Redirect())
        self.lock = threading.Lock()
        self.cache = OrderedDict()
        self.next_request = 0

    def _json(self, path, params):
        url = self.base + path + ("?" + urlencode(params) if params else "")
        with self.lock:
            cached = self.cache.get(url)
            if cached and cached[0] > time.monotonic():
                self.cache.move_to_end(url)
                return cached[1]
            remaining = self.next_request - time.monotonic()
            if remaining > 1:
                raise StoreError(f"{self.name} 正在限流，请稍后重试。", 429,
                                 retry_after=max(1, int(remaining) + 1))
            time.sleep(max(0, remaining))
            request = Request(url, headers={"Accept": "application/json",
                              "User-Agent": "LexiVault/0.4 (local research workspace)"})
            try:
                with self.opener.open(request, timeout=20) as response:
                    payload = response.read(8 * 1024 * 1024 + 1)
            except HTTPError as error:
                with error:
                    if error.code == 429:
                        delay = error.headers.get("Retry-After", "30")
                        delay = min(3600, max(1, int(delay))) if delay.isdecimal() else 30
                        self.next_request = time.monotonic() + delay
                        raise StoreError(f"{self.name} 正在限流，请稍后重试。", 429,
                                         retry_after=delay) from error
                    if error.code == 404:
                        raise StoreError(f"{self.name} 没有找到这篇文献。", 404) from error
                    raise StoreError(f"{self.name} 暂时无法响应（HTTP {error.code}）。", 502) from error
            except (OSError, HTTPException) as error:
                raise StoreError(f"无法连接 {self.name}，请检查网络后重试。", 502) from error
            finally:
                self.next_request = max(self.next_request, time.monotonic() + 0.6)
            if len(payload) > 8 * 1024 * 1024:
                raise StoreError(f"{self.name} 返回的数据过大，请减少每页结果数量。", 502)
            try:
                result = json.loads(payload)
            except ValueError as error:
                raise StoreError(f"{self.name} 返回了无法读取的结果。", 502) from error
            if not isinstance(result, dict):
                raise StoreError(f"{self.name} 返回了无法读取的结果。", 502)
            self.cache[url] = (time.monotonic() + 300, result)
            self.cache.move_to_end(url)
            while len(self.cache) > 80:
                self.cache.popitem(last=False)
            return result


def in_years(paper, first, last):
    return paper and (first <= paper["year"] <= last if paper["year"] else first == 1900 and last == 2100)


class Crossref(PublicJSON):
    name, base = "Crossref", "https://api.crossref.org"

    @staticmethod
    def identity(value):
        return doi_from(value)

    def article(self, identity):
        paper = parse_crossref(self._json("/works/" + quote(identity, safe=""), {}).get("message"))
        if paper and paper["id"] == identity:
            return paper
        raise StoreError("这条 Crossref 记录已更新，请重新检索。", 404)

    def search(self, query, year_from, year_to, sort, start, limit):
        identity = self.identity(query)
        if identity:
            try:
                paper = self.article(identity)
            except StoreError as error:
                if error.status != 404:
                    raise
                paper = None
            found = bool(in_years(paper, year_from, year_to))
            return {"total": int(found), "items": [paper] if found and not start else []}
        params = {"query.bibliographic": query, "rows": limit, "offset": start,
                  "filter": f"from-pub-date:{year_from}-01-01,until-pub-date:{year_to}-12-31"}
        if sort != "relevance":
            params.update(sort="published", order="asc" if sort == "oldest" else "desc")
        message = self._json("/works", params).get("message")
        if not isinstance(message, dict) or not isinstance(message.get("items"), list) or type(message.get("total-results")) is not int:
            raise StoreError("Crossref 返回了无法读取的检索结果。", 502)
        return {"total": message["total-results"],
                "items": [paper for row in message["items"] if (paper := parse_crossref(row))]}

    def download(self, paper, target):
        raise StoreError("Crossref 提供题录，不提供可确认开放的 PDF；已保存题录，请到来源页查看全文。", 404)


def parse_crossref(row):
    if not isinstance(row, dict):
        return None
    identity = doi_from(row.get("DOI"))
    titles = row.get("title")
    title = plain(titles[0], 500) if isinstance(titles, list) and titles else ""
    if not identity or not title:
        return None
    year = None
    for field in ("published", "published-print", "published-online", "issued"):
        parts = mapping(row.get(field)).get("date-parts")
        if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
            value = parts[0][0]
            if type(value) is int and 1000 <= value <= 2200:
                year = value
                break
    authors = []
    for entry in entries(row.get("author"))[:100]:
        if isinstance(entry, dict):
            name = entry.get("name") or " ".join(str(entry.get(k) or "") for k in ("given", "family"))
            if name.strip():
                authors.append(plain(name, 200))
    return {"id": identity, "title": title, "authors": authors, "year": year,
            "abstract": plain(row.get("abstract")), "doi": identity,
            "source_url": "https://doi.org/" + quote(identity, safe="/"),
            "tags": [plain(tag, 60) for tag in entries(row.get("subject"))[:8]],
            "document_type": "preprint" if row.get("type") == "posted-content" else "paper",
            "is_oa": False, "pdf_available": False}


class EuropePMC(PublicJSON):
    name, base = "Europe PMC", "https://www.ebi.ac.uk/europepmc/webservices/rest"

    def __init__(self):
        super().__init__()
        self.cursors = OrderedDict()
        self.cursor_lock = threading.Lock()

    @staticmethod
    def identity(value):
        if isinstance(value, str) and re.fullmatch(r"[A-Z]{2,10}:[A-Za-z0-9_.-]{1,64}", value):
            return value
        return None

    def search(self, query, year_from, year_to, sort, start, limit):
        identity, doi = self.identity(query), doi_from(query)
        if identity:
            source, native = identity.split(":", 1)
            expression = f'SRC:{source} AND EXT_ID:"{native}"'
        elif doi:
            expression = 'DOI:"' + doi.replace('"', '') + '"'
        elif re.fullmatch(r"PMC[0-9]+", query, re.I):
            expression = "PMCID:" + query.upper()
        elif query.isdecimal():
            expression = "SRC:MED AND EXT_ID:" + query
        else:
            expression = "(" + query + ")"
        expression += f" AND FIRST_PDATE:[{year_from}-01-01 TO {year_to}-12-31]"
        params = {"query": expression, "format": "json", "resultType": "core"}
        if sort != "relevance":
            params["sort"] = "FIRST_PDATE_D " + ("asc" if sort == "oldest" else "desc")
        cursor_key = (expression, sort, limit)
        with self.cursor_lock:
            cursors = self.cursors.get(cursor_key, {})
            cursor = cursors.get(start)
        # Normal 'continue loading' uses the native cursor. A random offset needs
        # one bounded prefix request, never an unbounded walk through remote pages.
        skip = 0 if cursor is not None else start
        params.update(cursorMark=cursor or "*", pageSize=min(1000, skip + limit))
        response = self._json("/search", params)
        result_list = response.get("resultList")
        rows = result_list.get("result") if isinstance(result_list, dict) else None
        total = response.get("hitCount")
        if not isinstance(rows, list) or type(total) is not int:
            raise StoreError("Europe PMC 返回了无法读取的检索结果。", 502)
        with self.cursor_lock:
            cursors = self.cursors.setdefault(cursor_key, {})
            if response.get("nextCursorMark") and len(rows) == params["pageSize"]:
                cursors[start + limit] = response["nextCursorMark"]
            self.cursors.move_to_end(cursor_key)
            while len(self.cursors) > 80:
                self.cursors.popitem(last=False)
        return {"total": total, "items": [paper for row in rows[skip:skip + limit]
                                          if (paper := parse_europepmc(row))]}

    def article(self, identity):
        data = self.search(identity, 1900, 2100, "relevance", 0, 1)
        for paper in data["items"]:
            if paper["id"] == identity:
                return paper
        raise StoreError("Europe PMC 没有找到这篇文献，请重新检索。", 404)

    def download(self, paper, target):
        failure = None
        for url in paper["public_pdf_urls"]:
            try:
                download_pdf(url, target)
                return
            except StoreError as error:
                failure = error
        raise failure or StoreError("Europe PMC 未提供可获取的开放 PDF，已保留题录和来源链接。", 404)


def parse_europepmc(row):
    if not isinstance(row, dict):
        return None
    identity = EuropePMC.identity(str(row.get("source", "")) + ":" + str(row.get("id", "")))
    title = plain(row.get("title"), 500)
    if not identity or not title:
        return None
    authors = [plain(entry.get("fullName"), 200) for entry in
               entries(mapping(row.get("authorList")).get("author"))[:100] if isinstance(entry, dict)]
    if not any(authors) and row.get("authorString"):
        authors = [plain(row["authorString"], 200)]
    urls = []
    for link in entries(mapping(row.get("fullTextUrlList")).get("fullTextUrl")):
        if (isinstance(link, dict) and link.get("availabilityCode") == "OA"
                and str(link.get("documentStyle", "")).lower() == "pdf" and https_url(link.get("url"))):
            urls.append(link["url"])
    # FIRST_PDATE drives filtering and sorting. Journal issue years may differ.
    year = str(row.get("firstPublicationDate") or row.get("pubYear", ""))[:4]
    return {"id": identity, "title": title, "authors": [name for name in authors if name],
            "year": int(year) if year.isdecimal() and 1000 <= int(year) <= 2200 else None,
            "abstract": plain(row.get("abstractText")), "doi": doi_from(row.get("doi")),
            "source_url": "https://europepmc.org/article/" + identity.replace(":", "/"),
            "tags": [plain(tag, 60) for tag in entries(mapping(row.get("keywordList")).get("keyword"))[:8]],
            "document_type": "preprint" if row.get("source") == "PPR" else "paper",
            "is_oa": row.get("isOpenAccess") == "Y" or bool(urls),
            "public_pdf_urls": list(dict.fromkeys(urls))[:3], "pdf_available": bool(urls)}
