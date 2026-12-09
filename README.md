# regex-lab-api

Test regular expressions against text, get plain-language,
token-by-token explanations of what a pattern means, replace matches
(with backreferences), and split text on a pattern — deterministic, no
LLM, no API key.

Built with FastAPI. The only runtime dependencies are `fastapi` and
`uvicorn`.

## Run locally

```bash
pip install -r requirements.txt
uvicorn app:app --port 8000
```

## Endpoints

| Method | Path       | Description                              |
| ------ | ---------- | ---------------------------------------- |
| GET    | `/`        | Service info and endpoint list           |
| GET    | `/health`  | Health check → `{"status": "ok", ...}`   |
| POST   | `/test`    | Run a pattern against a text             |
| POST   | `/explain` | Explain a pattern token by token         |
| POST   | `/replace` | Replace matches, with backreference support |
| POST   | `/split`   | Split text on every match of a pattern   |

All errors use a consistent shape: `{"error": "..."}`.
CORS is wide open — this is a developer tool.

## Examples

### Test a pattern

```bash
curl -X POST http://localhost:8000/test \
  -H 'Content-Type: application/json' \
  -d '{"pattern": "(\\w+)@(\\w+)", "text": "mail bob@corp x"}'
```

Response:

```json
{
  "matches": [
    {"match": "bob@corp", "index": 5, "groups": ["bob", "corp"]}
  ],
  "count": 1
}
```

Request fields:

- `pattern` (string, required) — the regular expression (max 500 chars).
- `text` (string, required) — the text to search (max 20,000 chars).
- `flags` (string, optional) — any of `i` (case-insensitive) and `m`
  (multiline). Anything else is rejected with `400`.

An invalid pattern answers `400`, e.g.
`{"error": "Invalid regular expression: missing ), unterminated subpattern at position 0"}`.
Matches are capped at 1,000.

### Explain a pattern

```bash
curl -X POST http://localhost:8000/explain \
  -H 'Content-Type: application/json' \
  -d '{"pattern": "^\\d{3}-\\d{4}$"}'
```

Response:

```json
{
  "parts": [
    {"token": "^", "meaning": "start of the string (or of a line, with flag m)"},
    {"token": "\\d", "meaning": "a digit (0-9)"},
    {"token": "{3}", "meaning": "exactly 3 of the previous element"},
    {"token": "-", "meaning": "the literal character '-'"},
    {"token": "\\d", "meaning": "a digit (0-9)"},
    {"token": "{4}", "meaning": "exactly 4 of the previous element"},
    {"token": "$", "meaning": "end of the string (or of a line, with flag m)"}
  ],
  "note": null
}
```

The explainer is a hand-written parser covering the common constructs:
anchors, character classes (including ranges and negation), escapes,
quantifiers (including `{n,m}` and lazy forms), capture and non-capturing
groups, named groups, backreferences, lookaheads/lookbehinds, and
alternation. Constructs outside that set are flagged in `note` while the
recognised parts are still explained.

### Replace matches

```bash
curl -X POST http://localhost:8000/replace \
  -H 'Content-Type: application/json' \
  -d '{"pattern": "(\\w+)@(\\w+)", "replacement": "\\2/\\1", "text": "mail bob@corp x"}'
```

```json
{"result": "mail corp/bob x", "replacements": 1}
```

Backreferences (`\1`, `\g<name>`) work in `replacement`. Optional
`count` limits how many matches are replaced (0 = all, the default);
`flags` accepts the same `i` / `m` as `/test`.

### Split on a pattern

```bash
curl -X POST http://localhost:8000/split \
  -H 'Content-Type: application/json' \
  -d '{"pattern": "\\s*,\\s*", "text": "a, b ,c"}'
```

```json
{"parts": ["a", "b", "c"], "count": 3}
```

Optional `maxsplit` caps the number of splits (0 = no limit). Capture
groups inside the pattern never leak into the returned parts.

## Tests

```bash
pip install pytest httpx
pytest
```

## License

MIT — Yoga (yogaad)
