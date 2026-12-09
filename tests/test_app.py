"""Tests for regex-lab-api. Run: pip install pytest httpx && pytest."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def test_root_and_health():
    assert client.get("/").json()["service"] == "regex-lab-api"
    assert client.get("/health").json()["status"] == "ok"


def test_test_endpoint():
    body = client.post("/test", json={"pattern": r"(\w+)@(\w+)", "text": "mail bob@corp x"}).json()
    assert body["count"] == 1
    assert body["matches"][0] == {"match": "bob@corp", "index": 5, "groups": ["bob", "corp"]}
    body = client.post("/test", json={"pattern": "cat", "text": "Cat cat", "flags": "i"}).json()
    assert body["count"] == 2
    bad = client.post("/test", json={"pattern": "(", "text": "x"})
    assert bad.status_code == 400 and "error" in bad.json()
    bad = client.post("/test", json={"pattern": "a", "text": "x", "flags": "x"})
    assert bad.status_code == 400


def test_explain_seven_tokens():
    body = client.post("/explain", json={"pattern": r"^\d{3}-\d{4}$"}).json()
    tokens = [p["token"] for p in body["parts"]]
    assert tokens == ["^", r"\d", "{3}", "-", r"\d", "{4}", "$"]
    assert body["parts"][1]["meaning"] == "a digit (0-9)"
    assert body["note"] is None


# ---------------------------------------------------------------- new endpoints
def test_replace_all_and_count():
    body = client.post("/replace", json={
        "pattern": r"\d+", "replacement": "#", "text": "a1 b22 c333",
    }).json()
    assert body == {"result": "a# b# c#", "replacements": 3}
    body = client.post("/replace", json={
        "pattern": r"\d+", "replacement": "#", "text": "a1 b22 c333", "count": 1,
    }).json()
    assert body == {"result": "a# b22 c333", "replacements": 1}


def test_replace_backreference():
    body = client.post("/replace", json={
        "pattern": r"(\w+)@(\w+)", "replacement": r"\2/\1", "text": "mail bob@corp x",
    }).json()
    assert body == {"result": "mail corp/bob x", "replacements": 1}
    bad = client.post("/replace", json={
        "pattern": r"(\w+)", "replacement": r"\9", "text": "abc",
    })
    assert bad.status_code == 400


def test_split():
    body = client.post("/split", json={"pattern": r"\s*,\s*", "text": "a, b ,c"}).json()
    assert body == {"parts": ["a", "b", "c"], "count": 3}
    body = client.post("/split", json={"pattern": r"\s+", "text": "a b  c d", "maxsplit": 2}).json()
    assert body == {"parts": ["a", "b", "c d"], "count": 3}
    # capture groups in the pattern must not leak into the parts
    body = client.post("/split", json={"pattern": r"(,)( )?", "text": "a, b,c"}).json()
    assert body == {"parts": ["a", "b", "c"], "count": 3}
    bad = client.post("/split", json={"pattern": "(", "text": "x"})
    assert bad.status_code == 400
