"""Answering questions about the owner's notes.

Capability #2. Points at a folder of plain text or markdown and searches it.
No index, no embeddings, no database -- for a personal notes folder, grep with
a bit of ranking is fast, predictable, and debuggable. Swap the search for
something cleverer later; the tool's contract with the model won't change.

Note content is treated as untrusted: it is the owner's folder, but notes get
pasted into from the outside world all the time.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import Registry, ToolContext, ToolError, ToolResult

TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".rst", ".org"}
MAX_FILE_BYTES = 2_000_000
DEFAULT_MAX_RESULTS = 5
CONTEXT_LINES = 2


def notes_dir(ctx: ToolContext) -> Path:
    configured = ctx.cfg.get("notes.dir")
    if not configured:
        raise ToolError(
            "No notes folder is configured. Set notes.dir in config.toml to the "
            "folder holding the owner's notes."
        )
    path = ctx.cfg.path("notes.dir")
    if not path.is_dir():
        raise ToolError(f"The notes folder {path} does not exist.")
    return path


def _iter_note_files(root: Path) -> list[Path]:
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file()
        and p.suffix.lower() in TEXT_SUFFIXES
        and not any(part.startswith(".") for part in p.relative_to(root).parts)
        and p.stat().st_size <= MAX_FILE_BYTES
    )


def _score(haystack: str, terms: list[str]) -> int:
    return sum(haystack.count(t) for t in terms)


def register(registry: Registry) -> None:
    @registry.tool(
        "search_notes",
        "Use this to answer questions about the owner's own notes -- meeting "
        "notes, ideas, anything in their notes folder. Pass the words you would "
        "search for, not a whole question. Returns matching passages with the "
        "file each came from, so you can cite where an answer came from.",
        {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search words, e.g. 'supplier pricing Almaty'.",
                },
                "max_results": {
                    "type": "integer",
                    "description": f"How many passages to return (default {DEFAULT_MAX_RESULTS}).",
                },
            },
            "required": ["query"],
        },
        returns_untrusted=True,
    )
    def search_notes(
        ctx: ToolContext, query: str, max_results: int = DEFAULT_MAX_RESULTS
    ) -> ToolResult:
        root = notes_dir(ctx)
        terms = [t for t in re.findall(r"[\w']+", query.lower()) if len(t) > 1]
        if not terms:
            raise ToolError("Give me at least one search word longer than one letter.")

        max_results = max(1, min(int(max_results), 20))
        hits: list[tuple[int, str]] = []

        for path in _iter_note_files(root):
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            rel = path.relative_to(root)
            for idx, line in enumerate(lines):
                score = _score(line.lower(), terms)
                if not score:
                    continue
                start = max(0, idx - CONTEXT_LINES)
                end = min(len(lines), idx + CONTEXT_LINES + 1)
                passage = "\n".join(lines[start:end]).strip()
                hits.append((score, f"--- {rel}:{idx + 1}\n{passage}"))

        if not hits:
            return ToolResult(
                f"No notes in {root} mention {' or '.join(terms)}.", untrusted=False
            )

        hits.sort(key=lambda h: -h[0])
        body = "\n\n".join(text for _, text in hits[:max_results])
        more = len(hits) - max_results
        tail = f"\n\n({more} more matches not shown.)" if more > 0 else ""
        return ToolResult(body + tail, untrusted=True)

    @registry.tool(
        "list_notes",
        "Use this to see what note files exist, when you need to know what the "
        "owner has written about rather than search for specific words.",
        {"type": "object", "properties": {}, "required": []},
    )
    def list_notes(ctx: ToolContext) -> str:
        root = notes_dir(ctx)
        files = _iter_note_files(root)
        if not files:
            return f"No note files found in {root}."
        listing = "\n".join(str(p.relative_to(root)) for p in files[:200])
        extra = f"\n({len(files) - 200} more)" if len(files) > 200 else ""
        return f"{len(files)} notes in {root}:\n{listing}{extra}"
