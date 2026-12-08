"""PulseMKT — 大模型实时桥接层（以 DeepSeek 为主引擎，支持结构化 JSON 输出与错误透明化）

严禁硬编码密钥，仅通过环境变量或本目录 .env 读取。
支持：
- DeepSeek API (`DEEPSEEK_API_KEY` -> `deepseek-chat`，原生支持 json_object 结构化输出)
- 可选 Moonshot Kimi API (`KIMI_API_KEY`)
- 可选通用 OpenAI 兼容接口 (`OPENAI_API_KEY`)
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_local_env() -> Dict[str, str]:
    env_file = BASE_DIR / ".env"
    vals: Dict[str, str] = {}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            val = v.strip().strip('"').strip("'")
            if val:
                vals[k.strip()] = val
    return vals


def _get_val(name: str, local_env: Dict[str, str], default: str = "") -> str:
    return (os.environ.get(name) or local_env.get(name) or default).strip()


def get_provider_configs() -> Dict[str, Dict[str, Any]]:
    """Return configured live LLM provider endpoints without exposing raw keys."""
    local_env = _load_local_env()
    out: Dict[str, Dict[str, Any]] = {}

    ds_key = _get_val("DEEPSEEK_API_KEY", local_env)
    if ds_key:
        out["deepseek"] = {
            "id": "deepseek",
            "label": "DeepSeek",
            "api_key": ds_key,
            "base_url": _get_val("PULSEMKT_BASE_URL", local_env, "https://api.deepseek.com/v1"),
            "model": _get_val("PULSEMKT_MODEL", local_env, "deepseek-chat"),
            "supports_json_mode": True,
            "extra": {},
        }

    kimi_key = _get_val("KIMI_API_KEY", local_env)
    if kimi_key:
        kimi_model = _get_val("KIMI_MODEL", local_env, "kimi-k3")
        extra = {"thinking": {"type": "disabled"}} if kimi_model.startswith("kimi-k") else {}
        out["kimi"] = {
            "id": "kimi",
            "label": "Kimi",
            "api_key": kimi_key,
            "base_url": _get_val("KIMI_BASE_URL", local_env, "https://api.moonshot.cn/v1"),
            "model": kimi_model,
            "supports_json_mode": False,
            "extra": extra,
        }

    oa_key = _get_val("OPENAI_API_KEY", local_env)
    if oa_key:
        out["openai"] = {
            "id": "openai",
            "label": "OpenAI",
            "api_key": oa_key,
            "base_url": _get_val("OPENAI_BASE_URL", local_env, "https://api.openai.com/v1"),
            "model": _get_val("OPENAI_MODEL", local_env, "gpt-4o-mini"),
            "supports_json_mode": True,
            "extra": {},
        }
    return out


def get_llm_status() -> Dict[str, Any]:
    provs = get_provider_configs()
    if not provs:
        return {
            "configured": False,
            "provider": "本地规则引擎（未配置 API Key）",
            "model": "pulsemkt-local-fallback",
            "base_url": "",
            "active_providers": [],
            "provider_models": {},
            "mode": "local_engine",
        }
    labels = [p["label"] for p in provs.values()]
    first = next(iter(provs.values()))
    return {
        "configured": True,
        "provider": " + ".join(labels),
        "model": " / ".join(p["model"] for p in provs.values()),
        "base_url": first["base_url"],
        "active_providers": list(provs.keys()),
        "provider_models": {k: v["model"] for k, v in provs.items()},
        "mode": "llm_live",
    }


def _extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    text = (raw_text or "").strip()
    if not text:
        return None
    # Strip markdown code fences if present
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    try:
        obj = json.loads(text)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        pass
    # Fallback: locate outermost braces
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            return obj if isinstance(obj, dict) else None
        except json.JSONDecodeError:
            return None
    return None


def _provider_order(provs: Dict[str, Dict[str, Any]], preferred: Optional[str]) -> List[Dict[str, Any]]:
    order: List[Dict[str, Any]] = []
    if preferred and preferred in provs:
        order.append(provs[preferred])
    for cand in ("deepseek", "openai", "kimi"):
        if cand in provs and provs[cand] not in order:
            order.append(provs[cand])
    return order


def call_provider_detailed(
    provider_id: Optional[str],
    system_prompt: str,
    user_prompt: str,
    timeout: int = 55,
    max_tokens: Optional[int] = 2800,
    temperature: float = 0.65,
    expect_json: bool = False,
) -> Tuple[Optional[str], Dict[str, Any]]:
    """Call configured provider(s) with automatic failover and transparent error metadata."""
    provs = get_provider_configs()
    if not provs:
        return None, {"provider": None, "model": None, "latency_ms": 0, "error": "未配置任何大模型 API Key"}

    errors: List[str] = []
    for cfg in _provider_order(provs, provider_id):
        t0 = time.perf_counter()
        url = cfg["base_url"].rstrip("/") + "/chat/completions"
        payload: Dict[str, Any] = {
            "model": cfg["model"],
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if cfg["id"] != "kimi":
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = int(max_tokens)
        if expect_json and cfg.get("supports_json_mode"):
            payload["response_format"] = {"type": "json_object"}
        if cfg.get("extra"):
            payload.update(cfg["extra"])

        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {cfg['api_key']}",
                "User-Agent": "PulseMKT/3.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                text = (data["choices"][0]["message"].get("content") or "").strip()
                latency_ms = int((time.perf_counter() - t0) * 1000)
                if text:
                    return text, {
                        "provider": cfg["label"],
                        "provider_id": cfg["id"],
                        "model": cfg["model"],
                        "latency_ms": latency_ms,
                        "error": None,
                    }
                errors.append(f"{cfg['label']} 返回空内容")
        except urllib.error.HTTPError as e:
            body_preview = ""
            try:
                body_preview = e.read().decode("utf-8", errors="ignore")[:180]
            except Exception:
                pass
            errors.append(f"{cfg['label']} HTTP {e.code}: {body_preview or e.reason}")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            errors.append(f"{cfg['label']} 网络/超时错误: {e}")
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            errors.append(f"{cfg['label']} 响应格式异常: {e}")

    return None, {
        "provider": None,
        "provider_id": None,
        "model": None,
        "latency_ms": 0,
        "error": "；".join(errors) or "模型调用失败",
    }


def call_json_llm(
    system_prompt: str,
    user_prompt: str,
    timeout: int = 60,
    max_tokens: int = 3000,
    temperature: float = 0.65,
    provider: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """Call LLM expecting a structured JSON object. Returns (dict_or_none, meta)."""
    raw, meta = call_provider_detailed(
        provider,
        system_prompt,
        user_prompt,
        timeout=timeout,
        max_tokens=max_tokens,
        temperature=temperature,
        expect_json=True,
    )
    if not raw:
        return None, meta
    parsed = _extract_json_object(raw)
    if parsed is None:
        meta = dict(meta)
        meta["error"] = f"{meta.get('provider') or 'LLM'} 输出未能解析为有效 JSON"
        return None, meta
    return parsed, meta


def call_provider(
    provider_id: Optional[str],
    system_prompt: str,
    user_prompt: str,
    timeout: int = 45,
    max_tokens: Optional[int] = 1500,
    temperature: float = 0.5,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Backward-compatible helper returning (reply_text, provider_id, model_name)."""
    text, meta = call_provider_detailed(
        provider_id,
        system_prompt,
        user_prompt,
        timeout=timeout,
        max_tokens=max_tokens,
        temperature=temperature,
        expect_json=False,
    )
    return text, meta.get("provider_id"), meta.get("model")


def polish_with_llm(
    system_prompt: str,
    user_prompt: str,
    timeout: int = 45,
    max_tokens: Optional[int] = 1500,
    temperature: float = 0.5,
    provider: Optional[str] = None,
) -> Optional[str]:
    text, _, _ = call_provider(
        provider,
        system_prompt,
        user_prompt,
        timeout=timeout,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    return text
