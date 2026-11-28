#!/usr/bin/env python3
"""Copy Cursor agent transcripts for this project into chat-logs/cursor/.

Secrets from Zepto curls (tokens, cookies) are redacted so the folder is
safe to zip for the Netr submission.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(__file__).resolve().parent / "cursor"
EASY_NAMES = (
    ROOT / "chatLogs.md",
    Path(__file__).resolve().parent / "chatLogs.md",
)

CANDIDATES = [
    Path.home() / ".cursor" / "projects" / "c-Users-User-netr-homeassesment" / "agent-transcripts",
    Path(os.environ.get("USERPROFILE", str(Path.home())))
    / ".cursor"
    / "projects"
    / "c-Users-User-netr-homeassesment"
    / "agent-transcripts",
]

REDACT_PATTERNS = [
    (re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), "<JWT>"),
    (
        re.compile(
            r"((?:aws-waf-token|accessToken|refreshToken|x-xsrf-token|XSRF-TOKEN|x-csrf-secret|csrfSecret)"
            r'(?:\\?"\s*:\s*\\?"|=|: ))[^;\s"\']+',
            re.I,
        ),
        r"\1<REDACTED>",
    ),
    (re.compile(r"(LLM_API_KEY=)\S+"), r"\1<REDACTED>"),
]


def redact(text: str) -> str:
    for pat, repl in REDACT_PATTERNS:
        text = pat.sub(repl, text)
    return text


def _text_from(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        bits = []
        for part in content:
            if isinstance(part, str):
                bits.append(part)
            elif isinstance(part, dict) and part.get("type") in (None, "text"):
                bits.append(part.get("text") or part.get("content") or "")
        return "\n".join(b for b in bits if b)
    if isinstance(content, dict):
        if "content" in content:
            return _text_from(content.get("content"))
        return content.get("text") or ""
    return str(content)


def to_markdown(path: Path) -> str:
    """User + assistant prose only (skip tool dumps)."""
    lines = ["# chatLogs", ""]
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        role = obj.get("role") or obj.get("type") or ""
        if role not in {"user", "assistant"}:
            continue
        payload = obj.get("message") or obj.get("content") or obj
        text = _text_from(payload)
        text = redact(text).strip()
        if not text:
            continue
        # Drop the XML-ish timestamp wrapper Cursor injects.
        text = re.sub(r"<timestamp>.*?</timestamp>\s*", "", text, flags=re.S)
        text = re.sub(r"<user_query>\s*", "", text)
        text = re.sub(r"\s*</user_query>", "", text)
        heading = "You" if role == "user" else "Assistant"
        lines.append(f"## {heading}")
        lines.append("")
        lines.append(text)
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def main() -> None:
    src = next((p for p in CANDIDATES if p.exists()), None)
    OUT.mkdir(parents=True, exist_ok=True)
    if src is None:
        print("No Cursor agent-transcripts folder found yet.")
        for p in CANDIDATES:
            print(" ", p)
        return

    n = 0
    readable: list[str] = []
    for f in sorted(src.rglob("*.jsonl")) + sorted(src.rglob("*.json")):
        rel = f.relative_to(src)
        dest_dir = OUT / rel.parent
        dest_dir.mkdir(parents=True, exist_ok=True)
        redacted = redact(f.read_text(encoding="utf-8", errors="replace"))
        (dest_dir / f.name).write_text(redacted, encoding="utf-8")
        readable.append(to_markdown(f))
        n += 1
        print("wrote", (dest_dir / f.name).relative_to(OUT))

    if readable:
        easy = "\n\n---\n\n".join(readable)
        for dest in EASY_NAMES:
            dest.write_text(easy, encoding="utf-8")
            print("wrote", dest.relative_to(ROOT))

    for f in sorted(src.rglob("*.md")):
        rel = f.relative_to(src)
        dest = OUT / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(redact(f.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
        print("wrote", dest.relative_to(OUT))

    print(f"{n} transcript(s) from {src}")


if __name__ == "__main__":
    main()
