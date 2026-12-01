"""Download the public law texts from planalto.gov.br and save them as clean text.

Only real statute text is written. If a download fails the script exits non-zero and
leaves the corpus untouched: law text is never reconstructed from memory.

    python scripts/fetch_laws.py            # writes corpus/law/*.txt
"""

from __future__ import annotations

import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

CORPUS_LAW_DIR = Path(__file__).resolve().parent.parent / "corpus" / "law"
# planalto.gov.br resets connections from non-browser clients.
USER_AGENT = "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/120 Safari/537.36"
REQUEST_TIMEOUT_SECONDS = 90.0
MAX_ATTEMPTS = 4
RETRY_PAUSE_SECONDS = 3.0
FALLBACK_ENCODING = "cp1252"

ARTICLE_START = re.compile(r"^Art\.\s*\d+")
HEADING_START = re.compile(
    r"^(T[ÍI]TULO|CAP[ÍI]TULO|SE[ÇC][ÃA]O|SUBSE[ÇC][ÃA]O|LIVRO|PARTE)\b", re.IGNORECASE
)
DOCUMENT_END = re.compile(r"^Bras[íi]lia,")
WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class LawSource:
    filename: str
    url: str
    title: str


LAWS = (
    LawSource(
        "cdc.txt",
        "https://www.planalto.gov.br/ccivil_03/leis/l8078compilado.htm",
        "Código de Defesa do Consumidor (Lei 8.078/1990), texto compilado",
    ),
    LawSource(
        "decreto-7962.txt",
        "https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2013/decreto/d7962.htm",
        "Decreto 7.962/2013 (comércio eletrônico)",
    ),
)


def decode_page(raw: bytes) -> str:
    """Decode a planalto page: UTF-8 when valid, otherwise Windows-1252."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode(FALLBACK_ENCODING)


def extract_articles(html: str) -> list[str]:
    """Return one text block per article, in order, with HTML and headings removed.

    Paragraphs after an ``Art. N`` line (caput, §, incisos, alíneas) stay in the
    same block, one per line. Text before Art. 1 (preamble) is dropped.
    """
    soup = BeautifulSoup(html, "html.parser")
    blocks: list[list[str]] = []
    for paragraph in soup.find_all("p"):
        text = WHITESPACE.sub(" ", paragraph.get_text("")).strip()
        text = re.sub(r"\s+([,.;:)])", r"\1", text)
        if not text:
            continue
        if DOCUMENT_END.match(text):
            break
        if ARTICLE_START.match(text):
            blocks.append([text])
        elif blocks and not HEADING_START.match(text):
            blocks[-1].append(text)
    return ["\n".join(lines) for lines in blocks]


def render_law(title: str, url: str, articles: list[str]) -> str:
    header = f"{title}\nFonte: {url}\n"
    return header + "\n" + "\n\n".join(articles) + "\n"


def download(url: str) -> bytes:
    """GET with a few retries; raises RuntimeError after the last failed attempt."""
    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            response = httpx.get(
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT_SECONDS,
                follow_redirects=True,
            )
            response.raise_for_status()
            return response.content
        except httpx.HTTPError as exc:
            last_error = exc
            print(f"attempt {attempt}/{MAX_ATTEMPTS} failed for {url}: {exc}", file=sys.stderr)
            time.sleep(RETRY_PAUSE_SECONDS)
    raise RuntimeError(f"Could not download {url}: {last_error}")


def fetch_all(target_dir: Path = CORPUS_LAW_DIR) -> dict[str, int]:
    """Download every law and write it; returns the article count per file."""
    target_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for law in LAWS:
        articles = extract_articles(decode_page(download(law.url)))
        if not articles:
            raise RuntimeError(f"No articles parsed from {law.url}; page layout may have changed.")
        (target_dir / law.filename).write_text(
            render_law(law.title, law.url, articles), encoding="utf-8"
        )
        counts[law.filename] = len(articles)
    return counts


def main() -> int:
    try:
        counts = fetch_all()
    except RuntimeError as exc:
        print(f"ERROR: {exc}\nCorpus law files were NOT written.", file=sys.stderr)
        return 1
    for filename, count in counts.items():
        print(f"{filename}: {count} articles")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
