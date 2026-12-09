"""regex-lab-api — test and explain regular expressions.

POST /test    runs a pattern against a text and returns every match with
              its index and capture groups.
POST /explain breaks a pattern down token by token into plain meanings
              (hand-written parser for the common constructs).
POST /replace substitutes every match (backreferences supported) and
              reports how many replacements were made.
POST /split   splits a text on every match of a pattern.

No LLM, no API key — fully deterministic. Built with FastAPI; runtime
dependencies are only fastapi + uvicorn.
"""

import re
from typing import List, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

SERVICE = "regex-lab-api"
MAX_PATTERN_CHARS = 500
MAX_TEXT_CHARS = 20000
MAX_MATCHES = 1000

app = FastAPI(title=SERVICE, version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------- errors
def error_response(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": message})


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    first = errors[0] if errors else {}
    loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    msg = first.get("msg", "Invalid input")
    return error_response(422, f"{loc}: {msg}" if loc else msg)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return error_response(exc.status_code, str(exc.detail))


# ---------------------------------------------------------------- models
class TestRequest(BaseModel):
    pattern: str = Field(..., min_length=1)
    text: str
    flags: Optional[str] = None


class MatchItem(BaseModel):
    match: str
    index: int
    groups: List[Optional[str]]


class TestResponse(BaseModel):
    matches: List[MatchItem]
    count: int


class ExplainRequest(BaseModel):
    pattern: str = Field(..., min_length=1)


class ReplaceRequest(BaseModel):
    pattern: str = Field(..., min_length=1)
    replacement: str
    text: str
    flags: Optional[str] = None
    count: int = 0  # 0 = replace all


class ReplaceResponse(BaseModel):
    result: str
    replacements: int


class SplitRequest(BaseModel):
    pattern: str = Field(..., min_length=1)
    text: str
    flags: Optional[str] = None
    maxsplit: int = 0  # 0 = no limit


class SplitResponse(BaseModel):
    parts: List[str]
    count: int


class PartItem(BaseModel):
    token: str
    meaning: str


class ExplainResponse(BaseModel):
    parts: List[PartItem]
    note: Optional[str] = None


# ---------------------------------------------------------------- helpers
def compile_flags(flags: Optional[str]):
    value = 0
    for ch in (flags or ""):
        if ch == "i":
            value |= re.IGNORECASE
        elif ch == "m":
            value |= re.MULTILINE
        elif ch in " \t":
            continue
        else:
            return None, f"Unsupported flag: {ch!r} (supported: i, m)"
    return value, None


ESCAPES = {
    "d": "a digit (0-9)",
    "D": "a non-digit",
    "w": "a word character (letter, digit, or underscore)",
    "W": "a non-word character",
    "s": "a whitespace character",
    "S": "a non-whitespace character",
    "b": "a word boundary",
    "B": "a non-word boundary",
    "n": "a newline",
    "t": "a tab",
    ".": "a literal dot",
    "\\": "a literal backslash",
    "/": "a literal slash",
    "^": "a literal caret",
    "$": "a literal dollar sign",
    "*": "a literal asterisk",
    "+": "a literal plus sign",
    "?": "a literal question mark",
    "(": "a literal open parenthesis",
    ")": "a literal close parenthesis",
    "[": "a literal open bracket",
    "]": "a literal close bracket",
    "{": "a literal open brace",
    "}": "a literal close brace",
    "|": "a literal pipe",
}

CLASS_ESCAPES = {
    "d": "digits 0-9",
    "w": "word characters",
    "s": "whitespace",
    "n": "newline",
    "t": "tab",
    "-": "a hyphen",
    "]": "a close bracket",
    "\\": "a backslash",
    "^": "a caret",
}


def describe_class_body(body: str) -> str:
    """Describe the inside of a [...] character class."""
    pieces = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            esc = body[i + 1]
            pieces.append(CLASS_ESCAPES.get(esc, f"the character {esc!r}"))
            i += 2
        elif ch == "-" and pieces and i + 1 < len(body):
            pieces.append("through")
            i += 1
        else:
            pieces.append(f"'{ch}'")
            i += 1
    return ", ".join(pieces)


def explain_pattern(pattern: str):
    """Tokenise a regex pattern into (token, meaning) parts.

    Hand-written scanner for the common constructs. Returns (parts, note)
    where note is set when something outside the covered set was seen.
    """
    parts: List[PartItem] = []
    unknown = False
    i = 0
    n = len(pattern)

    def quantifier_meaning(tok: str) -> str:
        if tok == "*":
            return "zero or more of the previous element"
        if tok == "+":
            return "one or more of the previous element"
        if tok == "?":
            return "zero or one of the previous element (optional)"
        return tok  # {..} handled by caller

    while i < n:
        ch = pattern[i]

        if ch == "\\" and i + 1 < n:
            esc = pattern[i + 1]
            tok = pattern[i : i + 2]
            if esc in ESCAPES:
                parts.append(PartItem(token=tok, meaning=ESCAPES[esc]))
            elif esc.isdigit() and esc != "0":
                parts.append(PartItem(token=tok, meaning=f"backreference to capture group {esc}"))
            else:
                parts.append(PartItem(token=tok, meaning=f"the literal character {esc!r}"))
            i += 2
            continue

        if ch == "[":
            j = i + 1
            negated = False
            if j < n and pattern[j] == "^":
                negated = True
                j += 1
            if j < n and pattern[j] == "]":  # literal ] as first char
                j += 1
            body_start = j
            while j < n:
                if pattern[j] == "\\":
                    j += 2
                    continue
                if pattern[j] == "]":
                    break
                j += 1
            if j >= n:
                parts.append(PartItem(token=pattern[i:], meaning="unterminated character class"))
                unknown = True
                break
            body = pattern[body_start:j]
            tok = pattern[i : j + 1]
            desc = describe_class_body(body)
            if negated:
                meaning = f"any character EXCEPT: {desc}"
            else:
                meaning = f"one character from: {desc}"
            parts.append(PartItem(token=tok, meaning=meaning))
            i = j + 1
            continue

        if ch == "(":
            if pattern.startswith("(?:", i):
                parts.append(PartItem(token="(?:", meaning="start of a non-capturing group"))
                i += 3
            elif pattern.startswith("(?P<", i):
                end = pattern.find(">", i)
                if end == -1:
                    parts.append(PartItem(token="(?P<", meaning="start of a named capture group"))
                    i += 4
                else:
                    name = pattern[i + 4 : end]
                    parts.append(PartItem(token=pattern[i : end + 1], meaning=f"start of capture group named '{name}'"))
                    i = end + 1
            elif pattern.startswith("(?=", i):
                parts.append(PartItem(token="(?=", meaning="positive lookahead — what follows must match"))
                i += 3
            elif pattern.startswith("(?!", i):
                parts.append(PartItem(token="(?!", meaning="negative lookahead — what follows must NOT match"))
                i += 3
            elif pattern.startswith("(?<=", i):
                parts.append(PartItem(token="(?<=", meaning="positive lookbehind — what precedes must match"))
                i += 4
            elif pattern.startswith("(?<!", i):
                parts.append(PartItem(token="(?<!", meaning="negative lookbehind — what precedes must NOT match"))
                i += 4
            elif pattern.startswith("(?P=", i):
                end = pattern.find(")", i)
                if end == -1:
                    parts.append(PartItem(token="(?P=", meaning="backreference to a named group"))
                    i += 4
                else:
                    name = pattern[i + 4 : end]
                    parts.append(PartItem(token=pattern[i : end + 1], meaning=f"backreference to group named '{name}'"))
                    i = end + 1
            elif pattern.startswith("(?", i):
                parts.append(PartItem(token=pattern[i : i + 2], meaning="special group construct (not covered in detail)"))
                unknown = True
                i += 2
            else:
                parts.append(PartItem(token="(", meaning="start of a capture group"))
                i += 1
            continue

        if ch == ")":
            parts.append(PartItem(token=")", meaning="end of a group"))
            i += 1
            continue

        if ch == "{":
            end = pattern.find("}", i)
            if end != -1:
                inner = pattern[i + 1 : end]
                if re.fullmatch(r"\d+(,\d*)?|,\d+", inner):
                    tok = pattern[i : end + 1]
                    if "," not in inner:
                        meaning = f"exactly {inner} of the previous element"
                    else:
                        lo, _, hi = inner.partition(",")
                        if lo and hi:
                            meaning = f"between {lo} and {hi} of the previous element"
                        elif lo:
                            meaning = f"at least {lo} of the previous element"
                        else:
                            meaning = f"at most {hi} of the previous element"
                    parts.append(PartItem(token=tok, meaning=meaning))
                    i = end + 1
                    continue
            parts.append(PartItem(token="{", meaning="a literal open brace"))
            i += 1
            continue

        if ch in "*+?":
            tok = ch
            meaning = quantifier_meaning(ch)
            if i + 1 < n and pattern[i + 1] == "?":
                tok = ch + "?"
                meaning += ", lazy (as few as possible)"
                i += 1
            parts.append(PartItem(token=tok, meaning=meaning))
            i += 1
            continue

        if ch == ".":
            parts.append(PartItem(token=".", meaning="any character except a newline"))
            i += 1
            continue
        if ch == "^":
            parts.append(PartItem(token="^", meaning="start of the string (or of a line, with flag m)"))
            i += 1
            continue
        if ch == "$":
            parts.append(PartItem(token="$", meaning="end of the string (or of a line, with flag m)"))
            i += 1
            continue
        if ch == "|":
            parts.append(PartItem(token="|", meaning="alternation — match the left side OR the right side"))
            i += 1
            continue

        parts.append(PartItem(token=ch, meaning=f"the literal character '{ch}'"))
        i += 1

    note = None
    if unknown:
        note = "Some constructs are outside the covered set; only the recognised parts are explained."
    return parts, note


# ---------------------------------------------------------------- shared compile
def compile_pattern(pattern: str, flags: Optional[str]):
    """Returns (compiled, error_response). Exactly one of them is None."""
    if len(pattern) > MAX_PATTERN_CHARS:
        return None, error_response(400, f"Pattern too long (max {MAX_PATTERN_CHARS} characters)")
    flag_value, flag_error = compile_flags(flags)
    if flag_error:
        return None, error_response(400, flag_error)
    try:
        return re.compile(pattern, flag_value), None
    except re.error as exc:
        return None, error_response(400, f"Invalid regular expression: {exc}")


# ---------------------------------------------------------------- routes
@app.get("/")
def root():
    return {
        "service": SERVICE,
        "description": "Test regular expressions and get token-by-token explanations.",
        "endpoints": {
            "GET /": "Service info",
            "GET /health": "Health check",
            "POST /test": "Run a pattern against text {pattern, text, flags?}",
            "POST /explain": "Explain a pattern token by token {pattern}",
            "POST /replace": "Replace matches {pattern, replacement, text, flags?, count?}",
            "POST /split": "Split text on a pattern {pattern, text, flags?, maxsplit?}",
        },
    }


@app.get("/health")
def health():
    return {"status": "ok", "service": SERVICE}


@app.post("/test")
def test_regex(payload: TestRequest):
    if len(payload.pattern) > MAX_PATTERN_CHARS:
        return error_response(400, f"Pattern too long (max {MAX_PATTERN_CHARS} characters)")
    if len(payload.text) > MAX_TEXT_CHARS:
        return error_response(400, f"Text too long (max {MAX_TEXT_CHARS} characters)")
    flags, flag_error = compile_flags(payload.flags)
    if flag_error:
        return error_response(400, flag_error)
    try:
        compiled = re.compile(payload.pattern, flags)
    except re.error as exc:
        return error_response(400, f"Invalid regular expression: {exc}")
    matches: List[MatchItem] = []
    try:
        for m in compiled.finditer(payload.text):
            matches.append(
                MatchItem(match=m.group(0), index=m.start(), groups=list(m.groups()))
            )
            if len(matches) >= MAX_MATCHES:
                break
    except Exception as exc:  # defensive: pathological patterns
        return error_response(400, f"Could not evaluate pattern: {exc}")
    return TestResponse(matches=matches, count=len(matches))


@app.post("/explain")
def explain_regex(payload: ExplainRequest):
    if len(payload.pattern) > MAX_PATTERN_CHARS:
        return error_response(400, f"Pattern too long (max {MAX_PATTERN_CHARS} characters)")
    try:
        re.compile(payload.pattern)
    except re.error as exc:
        return error_response(400, f"Invalid regular expression: {exc}")
    parts, note = explain_pattern(payload.pattern)
    return ExplainResponse(parts=parts, note=note)


@app.post("/replace")
def replace_regex(payload: ReplaceRequest):
    if len(payload.text) > MAX_TEXT_CHARS:
        return error_response(400, f"Text too long (max {MAX_TEXT_CHARS} characters)")
    if payload.count < 0:
        return error_response(400, "count must be >= 0 (0 replaces all matches)")
    compiled, err = compile_pattern(payload.pattern, payload.flags)
    if err is not None:
        return err
    try:
        result, n = compiled.subn(payload.replacement, payload.text, count=payload.count)
    except re.error as exc:
        return error_response(400, f"Invalid replacement: {exc}")
    except Exception as exc:  # defensive: pathological patterns
        return error_response(400, f"Could not evaluate pattern: {exc}")
    return ReplaceResponse(result=result, replacements=n)


@app.post("/split")
def split_regex(payload: SplitRequest):
    if len(payload.text) > MAX_TEXT_CHARS:
        return error_response(400, f"Text too long (max {MAX_TEXT_CHARS} characters)")
    if payload.maxsplit < 0:
        return error_response(400, "maxsplit must be >= 0 (0 means no limit)")
    compiled, err = compile_pattern(payload.pattern, payload.flags)
    if err is not None:
        return err
    try:
        parts = compiled.split(payload.text, maxsplit=payload.maxsplit)
    except Exception as exc:  # defensive: pathological patterns
        return error_response(400, f"Could not evaluate pattern: {exc}")
    # re.split interleaves capture groups; keep only the text pieces.
    if compiled.groups:
        step = compiled.groups + 1
        parts = parts[::step]
    return SplitResponse(parts=parts, count=len(parts))
