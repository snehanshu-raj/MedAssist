"""Check the configured LLM backends without starting the server.

    .venv\\Scripts\\python check_llm.py          # just the configured model
    .venv\\Scripts\\python check_llm.py --all    # probe every installed model

Probes the Ollama server (reachability, installed models, plain generation and
— crucially — tool calling), then reports whether it can actually stand in for
Gemini. MedAssist drives everything through function calling, so a model that
cannot emit tool calls is not a usable fallback no matter how good its prose.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx  # noqa: E402

from app.agents.ollama_llm import _TUNNEL_HEADERS  # noqa: E402
from app.config import settings  # noqa: E402

TOOL = {
    "type": "function",
    "function": {
        "name": "get_active_medications",
        "description": "List the medicines the user is currently taking.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}


def line(label: str, value: str) -> None:
    print(f"  {label:<22} {value}")


async def probe_model(client, base: str, model: str) -> dict:
    """Test one model for plain chat and for tool calling."""
    out = {"model": model, "chat": "", "tools": "", "usable": False}

    async def post(body):
        r = await client.post(f"{base}/api/chat", headers=_TUNNEL_HEADERS, json=body)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {"error": r.text[:200] or "(empty body)"}

    # 1. plain chat
    try:
        code, data = await post(
            {"model": model, "stream": False,
             "messages": [{"role": "user", "content": "Reply with exactly: OK"}]}
        )
        if data.get("error"):
            out["chat"] = f"FAIL ({data['error'][:90]})"
            return out
        if code != 200:
            out["chat"] = f"FAIL (HTTP {code})"
            return out
        out["chat"] = "ok"
    except Exception as exc:  # noqa: BLE001
        out["chat"] = f"FAIL ({type(exc).__name__}: {str(exc)[:70]})"
        return out

    # 2. tool calling — the capability the agents depend on
    try:
        code, data = await post(
            {"model": model, "stream": False, "tools": [TOOL],
             "messages": [{"role": "user",
                           "content": "What medicines am I taking? Use your tool."}]}
        )
        if data.get("error"):
            out["tools"] = f"NOT SUPPORTED ({data['error'][:70]})"
        elif (data.get("message") or {}).get("tool_calls"):
            out["tools"] = "YES"
            out["usable"] = True
        else:
            out["tools"] = "no call emitted"
    except Exception as exc:  # noqa: BLE001
        out["tools"] = f"FAIL ({type(exc).__name__})"
    return out


async def probe_all(base: str) -> int:
    """Probe every installed model and recommend one."""
    async with httpx.AsyncClient(timeout=300, follow_redirects=True) as c:
        r = await c.get(f"{base}/api/tags", headers=_TUNNEL_HEADERS)
        if r.status_code != 200:
            print(f"  GET /api/tags -> HTTP {r.status_code}")
            return 1
        models = [m["name"] for m in r.json().get("models", [])]
        if not models:
            print("  No models installed on that server.")
            return 1

        print(f"  Probing {len(models)} model(s) — this takes a moment each.\n")
        print(f"  {'MODEL':<24} {'CHAT':<10} {'TOOL CALLING'}")
        print(f"  {'-' * 24} {'-' * 10} {'-' * 34}")

        results = []
        for m in models:
            res = await probe_model(c, base, m)
            results.append(res)
            print(f"  {res['model']:<24} {res['chat']:<10} {res['tools']}")

    usable = [r["model"] for r in results if r["usable"]]
    print()
    if usable:
        print("  Usable for MedAssist agents (chat + tool calling):")
        for m in usable:
            print(f"    - {m}")
        if settings.ollama_model not in usable:
            print()
            print(f"  Your OLLAMA_MODEL is '{settings.ollama_model}', which is NOT usable.")
            print(f"  Set OLLAMA_MODEL={usable[0]} in backend/.env and restart.")
        return 0

    print("  None of the installed models can do tool calling, so none can run")
    print("  the agents. Pull one that can, e.g.:")
    print("    ollama pull qwen2.5:14b        (good tool support, modest size)")
    print("    ollama pull llama3.1:8b        (smaller, reliable tool calls)")
    return 2


async def main() -> int:
    base = settings.ollama_base_url.rstrip("/")
    model = settings.ollama_model
    if "--all" in sys.argv:
        if not base:
            print("  OLLAMA_BASE_URL not set in .env")
            return 1
        line("base url", base)
        print()
        return await probe_all(base)
    if not base or not model:
        print("  OLLAMA_BASE_URL / OLLAMA_MODEL not set in .env")
        return 1

    line("base url", base)
    line("model", model)
    line("provider mode", f"{settings.llm_provider_mode} -> {settings.llm_provider}")
    print()

    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as c:
        # 1. reachability + model list
        try:
            r = await c.get(f"{base}/api/tags", headers=_TUNNEL_HEADERS)
        except Exception as exc:  # noqa: BLE001
            line("reachable", f"NO - {type(exc).__name__}: {exc}")
            return 1

        if r.status_code != 200:
            line("GET /api/tags", f"HTTP {r.status_code}")
            body = r.text.strip()
            print()
            if r.status_code == 403 and not body:
                print("  403 with an empty body is Ollama refusing the request's Host")
                print("  header. Through a tunnel the Host is the tunnel domain, which")
                print("  Ollama rejects by default. On the machine running Ollama:")
                print()
                print("    ngrok http 11434 --host-header=\"localhost:11434\"")
                print()
                print("  or set OLLAMA_HOST=0.0.0.0:11434 and OLLAMA_ORIGINS=* and")
                print("  restart Ollama, then re-run this check.")
            else:
                print(f"  body: {body[:300]}")
            return 1

        try:
            models = [m["name"] for m in r.json().get("models", [])]
        except ValueError:
            line("GET /api/tags", "200 but not JSON (tunnel interstitial?)")
            return 1

        line("reachable", "yes")
        line("models installed", f"{len(models)}")
        for m in models:
            marker = "  <- configured" if m == model else ""
            print(f"      {m}{marker}")
        if model not in models:
            print()
            print(f"  WARNING: '{model}' is not installed on that server.")
            print(f"  Pull it (`ollama pull {model}`) or set OLLAMA_MODEL to one above.")
            return 1
        print()

        # 2. plain generation
        try:
            r = await c.post(
                f"{base}/api/chat",
                headers=_TUNNEL_HEADERS,
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
                    "stream": False,
                },
            )
            reply = (r.json().get("message") or {}).get("content", "")
            line("plain chat", f"OK - {reply.strip()[:60]!r}")
        except Exception as exc:  # noqa: BLE001
            line("plain chat", f"FAILED - {exc}")
            return 1

        # 3. tool calling - the capability MedAssist actually depends on
        try:
            r = await c.post(
                f"{base}/api/chat",
                headers=_TUNNEL_HEADERS,
                json={
                    "model": model,
                    "messages": [
                        {"role": "user", "content": "What medicines am I taking? Use your tool."}
                    ],
                    "tools": [TOOL],
                    "stream": False,
                },
            )
            data = r.json()
            if data.get("error"):
                line("tool calling", f"NOT SUPPORTED - {data['error'][:120]}")
                supported = False
            else:
                calls = (data.get("message") or {}).get("tool_calls") or []
                supported = bool(calls)
                if supported:
                    names = ", ".join(c["function"]["name"] for c in calls)
                    line("tool calling", f"YES - model called: {names}")
                else:
                    txt = (data.get("message") or {}).get("content", "")[:90]
                    line("tool calling", f"NO CALL EMITTED - replied with text: {txt!r}")
        except Exception as exc:  # noqa: BLE001
            line("tool calling", f"FAILED - {exc}")
            supported = False

    print()
    if supported:
        print("  This model can serve as a Gemini fallback for MedAssist.")
        return 0

    print("  This model answers text but did not emit a tool call.")
    print("  MedAssist routes everything through function calling (27 tools plus")
    print("  transfer_to_agent), so it would not work as a drop-in fallback.")
    print("  Try a tool-capable model, e.g. qwen2.5:32b, llama3.1:70b or mistral-nemo.")
    return 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
