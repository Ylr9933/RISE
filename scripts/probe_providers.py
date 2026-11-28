"""Connectivity probe for the provider keys in Study/api_key.md.

Prints only success/failure, latency and the reply text. Never prints keys.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

KEY_FILE = Path("/mnt/20t/xubuqiang/Study/api_key.md")


def parse(text: str) -> list[tuple[str, str]]:
    """Return (key, url) pairs, pairing each key with the nearest url after it."""
    keys = [(m.start(), m.group(1)) for m in re.finditer(r"(sk-[A-Za-z0-9\-_]{8,})", text)]
    urls = [(m.start(), m.group(1)) for m in re.finditer(r"(https?://[^\s\"']+)", text)]
    pairs: list[tuple[str, str]] = []
    for pos, key in keys:
        after = [(p, u) for p, u in urls if p > pos]
        url = after[0][1] if after else (urls[-1][1] if urls else "")
        pairs.append((key, url))
    return pairs


def probe(url: str, key: str, model: str, timeout: int = 60) -> tuple[bool, str]:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": "reply with the single word: ok"}],
        "max_tokens": 16,
    }).encode()
    req = urllib.request.Request(
        url.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:200].decode("utf-8", "replace")
        return False, f"{time.time() - started:5.1f}s HTTP {exc.code}: {detail}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{time.time() - started:5.1f}s {type(exc).__name__}: {str(exc)[:160]}"
    choice = (payload.get("choices") or [{}])[0]
    text = (choice.get("message") or {}).get("content", "")
    usage = payload.get("usage") or {}
    return True, f"{time.time() - started:5.1f}s OK reply={text!r} tokens={usage.get('total_tokens')}"


def main() -> int:
    text = KEY_FILE.read_text(encoding="utf-8")
    pairs = parse(text)
    print(f"parsed {len(pairs)} (key,url) pairs")
    models = ("gpt-5.6-luna", "gpt-5.4", "gpt-4o-mini", "gpt-4.1-mini")
    for index, (key, url) in enumerate(pairs, start=1):
        if not url:
            print(f"key#{index}: no url -> skipped")
            continue
        for model in models:
            ok, info = probe(url, key, model)
            print(f"key#{index} {url} model={model}: {info}")
            if ok:
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
