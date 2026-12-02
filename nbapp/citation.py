"""Explicit Crossref DOI lookup, offline cache access and notebook reference numbering."""
import datetime
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import quote, unquote

from . import VERSION, reference


def normalize_doi(value):
    doi = value.strip() if isinstance(value, str) else ""
    if doi.lower().startswith("https://doi.org/"):
        doi = unquote(doi[len("https://doi.org/"):])
    elif doi.lower().startswith("doi:"):
        doi = doi[4:].strip()
    if (not re.fullmatch(r"10\.[0-9]{4,9}/[^\s?#\\]+", doi) or
            not doi.isprintable()):
        raise reference.LookupError("Invalid DOI %r." % value)
    return doi.lower()


class Crossref(reference.ReferenceClient):
    service = "Crossref"

    @staticmethod
    def fetch_json(url):
        return reference._https_json(url, "api.crossref.org", "Crossref", "IntegratedNotebook/" + VERSION)

    def __init__(self, fetcher=None, limiter=None):
        super().__init__(fetcher or self.fetch_json, limiter)

    def work(self, doi):
        url = "https://api.crossref.org/works/" + quote(doi, safe="")
        try:
            doc = self._get(url)
        except reference.LookupError as exc:
            raise type(exc)("%s: %s" % (doi, exc)) from exc
        work = doc.get("message")
        if not isinstance(work, dict) or str(work.get("DOI", "")).lower() != doi:
            raise reference.LookupError("%s: Crossref returned a missing or different DOI." % doi)
        return work, url


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def _title(values):
    parser = _Text()
    parser.feed(next((v for v in values or [] if v.strip()), ""))
    parser.close()
    return " ".join("".join(parser.parts).split())


def _author(row):
    if not row.get("family"):
        return row.get("name") or row.get("given", "")
    given = row.get("given", "").replace(".-", "-")
    initials = ["-".join(p[0] + "." for p in token.split("-") if p)
                for token in re.split(r"[\s.]+", given.strip()) if token]
    return ", ".join(s for s in (row["family"], " ".join(initials)) if s)


def _year(work):
    for key in ("published-print", "issued"):
        for parts in (work.get(key) or {}).get("date-parts") or []:
            if parts and parts[0]:
                return str(parts[0])
    return ""


def _format(work, doi):
    title = _title(work.get("title", []))
    authors = [{k: a[k] for k in ("given", "family", "name") if isinstance(a.get(k), str)}
               for a in work.get("author") or []]
    byline = "; ".join(_author(a) for a in authors)
    kind = work["type"]
    year = _year(work)
    journal = _title(work.get("short-container-title", [])) or _title(work.get("container-title", []))
    volume = work.get("volume", "")
    pages = re.sub(r"\s*[-–—]+\s*", "–", work.get("page") or "")
    locator = pages or work.get("article-number", "")
    if kind == "journal-article":
        details = ", ".join(filter(None, [year, volume, locator]))
        publication = " ".join(filter(None, [journal, details]))
    else:
        container = _title(work.get("container-title", [])) or work.get("publisher", "")
        publication = ". ".join(s.rstrip(".") for s in (title, container, year) if s)
    citation = "".join(s.rstrip(".") + ". " for s in (byline, publication) if s) + "DOI: " + doi + "."
    return dict(citation=citation, title=title, authors=authors, type=kind, doi=doi)


def _cache_path(root, doi):
    name = hashlib.sha256(doi.encode("utf8")).hexdigest() + ".json"
    return Path(root) / "reference_cache" / "crossref" / name


def cached_citation(root, doi):
    """Read one cached result. A miss returns None and creates no files."""
    doi = normalize_doi(doi)
    try:
        saved = json.loads(_cache_path(root, doi).read_text(encoding="utf8"))
        fields = ("citation", "title", "authors", "type", "doi", "retrieved")
        return {**{k: saved[k] for k in fields}, "cached": True}
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise reference.LookupError("%s: Cannot read cached citation. Use --refresh." % doi) from exc


def cite(root, doi, refresh=False, client=None):
    doi = normalize_doi(doi)
    if not refresh:
        hit = cached_citation(root, doi)
        if hit is not None:
            return hit
    work, url = (client or Crossref()).work(doi)
    try:
        result = _format(work, doi)
    except (AttributeError, TypeError, KeyError, ValueError) as exc:
        raise reference.LookupError("%s: Incomplete Crossref metadata." % doi) from exc
    result["retrieved"] = datetime.date.today().isoformat()
    fields = ("title", "type", "short-container-title", "container-title", "publisher",
              "published-print", "issued", "volume", "page", "article-number")
    saved = dict(result, url=url, fields={k: work[k] for k in fields if k in work})
    path = _cache_path(root, doi)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        reference.atomic_text(path, json.dumps(saved, ensure_ascii=False, indent=2) + "\n")
    except OSError as exc:
        raise reference.LookupError("%s: Could not write citation cache." % doi) from exc
    return dict(result, cached=False)


def reference_entries(case):
    """Numeric references in the same precedence order for cite and draft."""
    def tables():
        yield case.cfg().get("references")
        for rid in case.ids():
            rec, _ = case.read(rid)
            sources = rec.get("sources")
            if isinstance(sources, dict):
                yield sources.get("refs")

    for refs in tables():
        if isinstance(refs, dict):
            for key, text in refs.items():
                if str(key).isascii() and str(key).isdigit():
                    yield int(key), text


def reference_number(case, doi, *, entries=None):
    """Prefer the case's existing number, then the first occurrence in record order."""
    pattern = re.compile(r"(?<![\w./])" + re.escape(normalize_doi(doi)) + r"(?=[.,;:)\]]*(?:\s|$))", re.I)
    highest = 0
    for number, text in reference_entries(case) if entries is None else entries:
        highest = max(number, highest)
        if isinstance(text, str) and pattern.search(re.sub(r"https?://(?:dx\.)?doi\.org/", " ", text, flags=re.I)):
            return number, True
    return highest + 1, False
