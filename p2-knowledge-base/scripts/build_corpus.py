"""Render the editable markdown policy sources into mixed formats and write the manifest.

    python scripts/build_corpus.py

Sources live in ``corpus/sources/*.md`` (edit those). Output goes to ``corpus/documents/`` in
the formats a real client would send: PDF, DOCX, HTML, markdown and plain text. The
manifest also lists the law files when ``scripts/fetch_laws.py`` has produced them.

The markdown subset understood here: ``# title``, ``## heading``, ``- bullet``, paragraphs.
Policy text is limited to Latin-1 characters because the PDF uses a core font.
"""

from __future__ import annotations

import html
import json
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

CORPUS_DIR = Path(__file__).resolve().parent.parent / "corpus"
FIXED_TIMESTAMP = datetime(2025, 1, 1)  # keeps binary outputs reproducible
POLICY_VALID_FROM = "2025-01-01"
PDF_FONT = "Helvetica"


@dataclass(frozen=True)
class Block:
    kind: str  # title | heading | bullet | paragraph
    text: str


@dataclass(frozen=True)
class PolicySpec:
    doc_id: str
    source_file: str
    output_file: str
    source: str
    kind: str


POLICIES = (
    PolicySpec("politica-troca", "troca.md", "politica-troca.pdf",
               "Política de Troca e Devolução", "policy"),
    PolicySpec("politica-reembolso", "reembolso.md", "politica-reembolso.docx",
               "Política de Reembolso", "policy"),
    PolicySpec("politica-frete", "frete.md", "politica-frete.html",
               "Política de Frete e Entrega", "policy"),
    PolicySpec("politica-garantia", "garantia.md", "politica-garantia.md",
               "Política de Garantia", "policy"),
    PolicySpec("faq", "faq.md", "faq.txt", "Perguntas frequentes (FAQ)", "faq"),
)

LAW_ENTRIES = (
    {
        "doc_id": "cdc",
        "path": "law/cdc.txt",
        "source": "CDC (Lei 8.078/1990)",
        "kind": "law",
        "valid_from": "1990-09-11",
    },
    {
        "doc_id": "decreto-7962",
        "path": "law/decreto-7962.txt",
        "source": "Decreto 7.962/2013",
        "kind": "law",
        "valid_from": "2013-03-15",
    },
)


def parse_blocks(markdown: str) -> list[Block]:
    blocks: list[Block] = []
    for raw in markdown.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("## "):
            blocks.append(Block("heading", line[3:].strip()))
        elif line.startswith("# "):
            blocks.append(Block("title", line[2:].strip()))
        elif line.startswith("- "):
            blocks.append(Block("bullet", line[2:].strip()))
        else:
            blocks.append(Block("paragraph", line))
    return blocks


def render_txt(blocks: list[Block]) -> str:
    lines: list[str] = []
    for block in blocks:
        prefix = "- " if block.kind == "bullet" else ""
        spacer = "" if block.kind == "bullet" else "\n"
        lines.append(f"{spacer}{prefix}{block.text}")
    return "\n".join(lines).strip() + "\n"


def render_html(blocks: list[Block]) -> str:
    parts: list[str] = []
    open_list = False
    for block in blocks:
        if open_list and block.kind != "bullet":
            parts.append("</ul>")
            open_list = False
        text = html.escape(block.text)
        if block.kind == "bullet":
            if not open_list:
                parts.append("<ul>")
                open_list = True
            parts.append(f"<li>{text}</li>")
        else:
            tag = {"title": "h1", "heading": "h2"}.get(block.kind, "p")
            parts.append(f"<{tag}>{text}</{tag}>")
    if open_list:
        parts.append("</ul>")
    title = next((html.escape(b.text) for b in blocks if b.kind == "title"), "Documento")
    body = "\n".join(parts)
    return (
        '<!doctype html>\n<html lang="pt-BR">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{title}</title>\n</head>\n<body>\n{body}\n</body>\n</html>\n"
    )


def render_docx(blocks: list[Block], path: Path) -> None:
    from docx import Document

    document = Document()
    document.core_properties.created = FIXED_TIMESTAMP
    document.core_properties.modified = FIXED_TIMESTAMP
    for block in blocks:
        if block.kind == "title":
            document.add_heading(block.text, level=0)
        elif block.kind == "heading":
            document.add_heading(block.text, level=2)
        elif block.kind == "bullet":
            document.add_paragraph(block.text, style="List Bullet")
        else:
            document.add_paragraph(block.text)
    document.save(str(path))


def render_pdf(blocks: list[Block], path: Path) -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_creation_date(FIXED_TIMESTAMP)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    styles = {"title": ("B", 16, 9), "heading": ("B", 12, 8)}
    for block in blocks:
        style, size, height = styles.get(block.kind, ("", 11, 6))
        text = f"- {block.text}" if block.kind == "bullet" else block.text
        text.encode("latin-1")  # fail with a clear error instead of dropping characters
        if block.kind == "heading":
            pdf.ln(3)
        pdf.set_font(PDF_FONT, style, size)
        pdf.multi_cell(0, height, text, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1)
    pdf.output(str(path))


def render_policy(spec: PolicySpec, sources_dir: Path, documents_dir: Path) -> Path:
    markdown = (sources_dir / spec.source_file).read_text(encoding="utf-8")
    blocks = parse_blocks(markdown)
    target = documents_dir / spec.output_file
    suffix = target.suffix
    if suffix == ".pdf":
        render_pdf(blocks, target)
    elif suffix == ".docx":
        render_docx(blocks, target)
    elif suffix == ".html":
        target.write_text(render_html(blocks), encoding="utf-8")
    elif suffix == ".txt":
        target.write_text(render_txt(blocks), encoding="utf-8")
    elif suffix == ".md":
        shutil.copyfile(sources_dir / spec.source_file, target)
    else:
        raise ValueError(f"Unsupported output format: {spec.output_file}")
    return target


def manifest_entries(corpus_dir: Path) -> list[dict[str, str]]:
    entries = [dict(entry) for entry in LAW_ENTRIES if (corpus_dir / entry["path"]).is_file()]
    for spec in POLICIES:
        entries.append(
            {
                "doc_id": spec.doc_id,
                "path": f"documents/{spec.output_file}",
                "source": spec.source,
                "kind": spec.kind,
                "valid_from": POLICY_VALID_FROM,
            }
        )
    return entries


def build_all(corpus_dir: Path = CORPUS_DIR) -> list[dict[str, str]]:
    sources_dir = corpus_dir / "sources"
    documents_dir = corpus_dir / "documents"
    documents_dir.mkdir(parents=True, exist_ok=True)
    for spec in POLICIES:
        render_policy(spec, sources_dir, documents_dir)
    entries = manifest_entries(corpus_dir)
    manifest = json.dumps(entries, ensure_ascii=False, indent=2) + "\n"
    (corpus_dir / "manifest.json").write_text(manifest, encoding="utf-8")
    return entries


def main() -> int:
    entries = build_all()
    law_count = sum(1 for entry in entries if entry["kind"] == "law")
    print(f"Built {len(entries) - law_count} policy documents; {law_count} law files listed.")
    if law_count < len(LAW_ENTRIES):
        print("WARNING: law files missing. Run scripts/fetch_laws.py.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
