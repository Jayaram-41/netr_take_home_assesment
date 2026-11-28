# AI chat logs (for the Netr submission)

The brief asks for the AI chat logs along with the work. Put them here so the zip/repo is self-contained.

## What to include

- This Cursor conversation (Part 2, and Part 1 when we do it), exported as markdown.
- Any other AI threads you used (ChatGPT, Claude, etc.).

## Export this Cursor chat

From the repo root:

```bash
python chat-logs/export_cursor_logs.py
```

That writes **`chatLogs.md`** at the repo root (and a copy here) so reviewers do not have to hunt a UUID filename. Cookies and JWTs from Zepto curls are redacted. Raw JSONL stays under `chat-logs/cursor/`.

You can also copy-paste from Cursor: open the chat → … menu → export, and drop the file in this folder.

Do not commit API keys if a log accidentally contains one.
 