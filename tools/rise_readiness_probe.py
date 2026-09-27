#!/usr/bin/env python3
"""Readiness probe: settle the five things a batch would otherwise discover late.

Run this before scheduling anything. Each check is cheap relative to the one after it, and
each names what it settles, because the failure modes here are all "discovered after the
compute was committed":

    a missing credential          fails at the first request of the first condition
    an endpoint that dropped a model   happens without notice on a shared gateway
    a proposer that stops emitting JSON   breaks the loop mid-run, not at startup
    an unreadable registry        this machine has failed a git fetch before
    a task image that will not run   costs hours, and is the last thing anyone checks

Stdlib only, so it runs before any environment is set up. It reports rather than raises:
the point is to learn what is wrong, and a probe that stops at the first problem hides the
other four.

    python3 tools/rise_readiness_probe.py                 # checks 1-3
    python3 tools/rise_readiness_probe.py --registry      # also check 4
    python3 tools/rise_readiness_probe.py --registry --container   # also check 5
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

#: Read through this project's own variables first, then fall back to the name the existing
#: agent config uses. The prefix matters -- an un-migrated upstream run must not be
#: silently redirected onto a different endpoint -- but refusing to start because a
#: variable is spelled two ways would be obstruction rather than rigour.
KEY_ENVS = ("RISE_SEARCH_API_KEY", "GPT_LUNA_API_KEY")
MODEL_ENVS = ("RISE_SEARCH_MODEL",)
BASE_URL_ENVS = ("RISE_SEARCH_BASE_URL",)
DEFAULT_MODEL = "gpt-6-luna"
DEFAULT_BASE_URL = "https://coding.tu-zi.com/v1"

#: The proposer contract, measured on this endpoint before: a long prompt, a large output
#: budget and a parseable object. The prompt is padded to the shape the search role uses so
#: a model that only fails on long inputs fails here.
PROBE_PROMPT_CHARS = 45000
PROBE_MAX_TOKENS = 20000
PROBE_SUFFIX = ('Reply with a JSON object only, with keys "component", "diff" and '
                '"hypothesis".')


def _first_env(names: tuple[str, ...]) -> tuple[str, str] | None:
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return name, value
    return None


def check_credential() -> dict:
    found = _first_env(KEY_ENVS)
    if found:
        name, value = found
        return {"check": "credential", "ok": True,
                "detail": f"{name} is set ({len(value)} characters)",
                "settles": "a credential exists, so the later checks can run"}
    return {"check": "credential", "ok": False,
            "detail": "none of " + ", ".join(KEY_ENVS) + " is set",
            "settles": "nothing can run without a credential",
            "fix": f"export {KEY_ENVS[0]}=<key>  (the agent config uses {KEY_ENVS[1]})"}


def _request(url: str, *, key: str, payload: dict | None = None,
             timeout: float = 180.0) -> tuple[int, str]:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        url, data=data,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST" if data else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001 -- a probe reports, it does not raise
        return 0, f"{type(exc).__name__}: {exc}"


def check_endpoint(*, key: str, base_url: str, model: str) -> dict:
    """Whether the endpoint still serves the model, before anything depends on it."""
    status, body = _request(f"{base_url.rstrip('/')}/models", key=key)
    if status != 200:
        return {"check": "endpoint", "ok": False,
                "detail": f"GET /models returned {status}: {body[:200]}",
                "settles": "the endpoint is reachable and answering"}
    try:
        names = [m.get("id", "") for m in json.loads(body).get("data", [])]
    except Exception as exc:  # noqa: BLE001
        return {"check": "endpoint", "ok": False,
                "detail": f"/models did not parse: {exc}", "settles": "the model list"}
    if model not in names:
        return {"check": "endpoint", "ok": False,
                "detail": f"{model} is not served; {len(names)} models available",
                "settles": "the model is still on this gateway",
                "fix": "pick another model or another endpoint, then re-run"}
    return {"check": "endpoint", "ok": True,
            "detail": f"{model} is served ({len(names)} models on this endpoint)",
            "settles": "the model is still on this gateway"}


def check_json_contract(*, key: str, base_url: str, model: str) -> dict:
    """The proposer contract: a long prompt, a large budget, a parseable object.

    A model that answers short prompts but truncates or prose-wraps at 20k tokens breaks a
    loop in the middle of a run rather than at startup, which is the expensive way to find
    out.
    """
    padding = ("The harness is being evolved. Prior attempts, their diffs and their "
               "measured effects follow.\n")
    prompt = (padding * (PROBE_PROMPT_CHARS // len(padding) + 1))[:PROBE_PROMPT_CHARS]
    payload = {"model": model, "max_tokens": PROBE_MAX_TOKENS,
               "messages": [{"role": "user", "content": prompt + "\n" + PROBE_SUFFIX}]}
    started = time.time()
    status, body = _request(f"{base_url.rstrip('/')}/chat/completions", key=key,
                            payload=payload)
    elapsed = time.time() - started
    if status != 200:
        return {"check": "json_contract", "ok": False,
                "detail": f"chat/completions returned {status}: {body[:300]}",
                "settles": "the proposer contract"}
    try:
        choice = json.loads(body)["choices"][0]
        text = choice["message"]["content"]
        usage = json.loads(body).get("usage", {})
    except Exception as exc:  # noqa: BLE001
        return {"check": "json_contract", "ok": False,
                "detail": f"response envelope did not parse: {exc}",
                "settles": "the proposer contract"}
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {"check": "json_contract", "ok": False,
                "detail": f"no JSON object in {len(text)} characters of output",
                "settles": "the proposer contract",
                "fix": "the search role needs a model that emits an object under a 20k "
                       "budget; this one does not"}
    try:
        parsed = json.loads(text[start:end + 1])
    except Exception as exc:  # noqa: BLE001
        return {"check": "json_contract", "ok": False,
                "detail": f"object found but did not parse: {exc}",
                "settles": "the proposer contract"}
    keys = sorted(parsed) if isinstance(parsed, dict) else []
    cached = usage.get("prompt_tokens_details", {}).get("cached_tokens")
    return {"check": "json_contract", "ok": True,
            "detail": (f"parseable object in {elapsed:.1f}s, keys {keys}, "
                       f"completion_tokens {usage.get('completion_tokens')}"
                       + (f", cached {cached}" if cached else "")),
            "settles": "the proposer contract -- long prompt, 20k budget, parseable object",
            "latency_s": round(elapsed, 1)}


def check_registry(path: str, expected_suite: str, expected_version: str,
                   expected_tasks: int, expected_pin: str | None = None) -> dict:
    """Whether the task set is reachable, is the one the design assumed, and is pinned.

    The version is matched loosely on purpose: the registry stores the full dataset id
    (`terminal-bench-2-1`) in its `version` field and Harbor derives the short `2.1` it
    prints and accepts on the command line, so an equality test against either spelling
    alone reports a healthy registry as broken. The pin is matched strictly, because the
    design's task count and split are derived from one specific commit and a moved pin
    silently changes the task set.
    """
    if not os.path.exists(path):
        return {"check": "registry", "ok": False, "detail": f"{path} does not exist",
                "settles": "the task set is reachable",
                "fix": "generate it with tools/rrsi/make_tb21_registry.py"}
    try:
        with open(path) as handle:
            registry = json.load(handle)
    except Exception as exc:  # noqa: BLE001
        return {"check": "registry", "ok": False,
                "detail": f"{path} did not parse: {exc}",
                "settles": "the task set is reachable"}

    # A bare list at the top level; the guarded form is normalised before the loop because
    # a `.get` on the default argument would be evaluated either way.
    entries = registry.get("datasets", []) if isinstance(registry, dict) else registry
    found = []
    for dataset in entries:
        if isinstance(dataset, dict):
            found.append((dataset.get("name"), str(dataset.get("version")),
                          list(dataset.get("tasks", []) or [])))

    def version_matches(declared: str) -> bool:
        return (declared == expected_version
                or declared.endswith("-" + expected_version)
                or declared == f"{expected_suite}-{expected_version.replace('.', '-')}")

    match = [f for f in found if f[0] == expected_suite and version_matches(f[1])]
    if not match:
        return {"check": "registry", "ok": False,
                "detail": f"{expected_suite}@{expected_version} not present; found "
                          f"{[(f[0], f[1]) for f in found]}",
                "settles": "the task set is reachable"}
    name, version, tasks = match[0]
    if len(tasks) != expected_tasks:
        return {"check": "registry", "ok": False,
                "detail": f"{name}@{version} lists {len(tasks)} tasks, expected "
                          f"{expected_tasks}",
                "settles": "the task set is the one the design assumed",
                "fix": "the split and the attempt budget are derived from the task count, "
                       "so a different count is a different design"}

    pins = {t.get("git_commit_id") for t in tasks if isinstance(t, dict)}
    if expected_pin and pins != {expected_pin}:
        return {"check": "registry", "ok": False,
                "detail": f"tasks are pinned to {sorted(p for p in pins if p)}, expected "
                          f"{expected_pin}",
                "settles": "the tasks are the ones the design was derived from",
                "fix": "a moved pin silently changes the task set; regenerate and re-derive "
                       "the split"}
    detail = f"{name}@{version} with {len(tasks)} tasks"
    if expected_pin:
        detail += f", pinned to {expected_pin[:12]}"
    return {"check": "registry", "ok": True, "detail": detail,
            "settles": "the task set is reachable, complete and pinned"}


def check_container(suite: str, version: str) -> dict:
    """One task end to end. The step that costs hours when it is wrong, and the last thing
    anyone checks."""
    command = ["harbor", "run", "-d", f"{suite}@{version}", "--limit", "1",
               "--registry-path", "tools/rrsi/tb21_registry.json"]
    which = subprocess.run(["which", "harbor"], capture_output=True, text=True)
    if which.returncode != 0:
        return {"check": "container", "ok": False,
                "detail": "harbor is not on PATH",
                "settles": "Docker, the task image and the scorer",
                "fix": "Harbor was installed editable into a conda env on this machine; "
                       "put that interpreter's bin on PATH"}
    started = time.time()
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=3600)
    except subprocess.TimeoutExpired:
        return {"check": "container", "ok": False,
                "detail": f"one task did not finish in 60 minutes: {' '.join(command)}",
                "settles": "Docker, the task image and the scorer"}
    elapsed = time.time() - started
    ok = proc.returncode == 0
    return {"check": "container", "ok": ok,
            "detail": (f"one {suite}@{version} task exited {proc.returncode} in "
                       f"{elapsed / 60:.1f} min"),
            "settles": "Docker, the task image and the scorer",
            "stderr_tail": (proc.stderr or "")[-400:] if not ok else ""}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", action="store_true",
                        help="also check the local registry (needs the file)")
    parser.add_argument("--container", action="store_true",
                        help="also run one task in a container (slow)")
    parser.add_argument("--registry-path", default="tools/rrsi/tb21_registry.json")
    parser.add_argument("--expect-pin", default=None,
                        help="the task commit the design was derived from")
    args = parser.parse_args()

    results: list[dict] = []
    credential = check_credential()
    results.append(credential)

    if credential["ok"]:
        key = _first_env(KEY_ENVS)[1]  # type: ignore[index]
        model = (_first_env(MODEL_ENVS) or ("", DEFAULT_MODEL))[1]
        base_url = (_first_env(BASE_URL_ENVS) or ("", DEFAULT_BASE_URL))[1]
        print(f"using model {model} at {base_url}", file=sys.stderr)
        results.append(check_endpoint(key=key, base_url=base_url, model=model))
        if results[-1]["ok"]:
            results.append(check_json_contract(key=key, base_url=base_url, model=model))

    if args.registry:
        results.append(check_registry(args.registry_path, "terminal-bench", "2.1", 89,
                                      args.expect_pin))
    if args.container:
        results.append(check_container("terminal-bench", "2.1"))

    print(json.dumps({"results": results,
                      "all_ok": all(r["ok"] for r in results)}, indent=2))
    for result in results:
        mark = "ok  " if result["ok"] else "FAIL"
        print(f"{mark} {result['check']:14s} {result['detail']}", file=sys.stderr)
        if not result["ok"]:
            if result.get("fix"):
                print(f"       fix: {result['fix']}", file=sys.stderr)
            print(f"       settles: {result.get('settles', '')}", file=sys.stderr)
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
