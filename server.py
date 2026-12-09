"""PulseMKT v3 — 独立 4 合 1 AI 整合营销与活动策划智能体工作台 (零第三方依赖 HTTP API + SQLite)

运行方式（macOS / Linux / Windows 通用）：
    python3 server.py --port 8790 --open
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import sqlite3
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, unquote, urlparse

from engine.campaign import PRESETS, QUICK_EXAMPLES, generate_campaign_plan, prepare_campaign_brief
from engine.content import CONTENT_EXAMPLES, generate_content_pack, prepare_content_brief
from engine.ingest import DATA_DIR, ingest_data_dir
from engine.intel import SNAPSHOT_PATH, analyze_intelligence, export_compact_snapshot, get_case_detail
from engine.llm_bridge import get_llm_status
from engine.roi import ROI_PRESETS, evaluate_roi

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DB_PATH = BASE_DIR / "data" / "pulsemkt.db"


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def init_db(db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS run_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent TEXT NOT NULL,
                title TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                summary TEXT NOT NULL,
                mode TEXT NOT NULL,
                created_at TEXT NOT NULL,
                result_json TEXT DEFAULT ''
            )
            """
        )
        # Safe migration for existing databases created by v1/v2
        cols = {row[1] for row in conn.execute("PRAGMA table_info(run_history)").fetchall()}
        if "result_json" not in cols:
            conn.execute("ALTER TABLE run_history ADD COLUMN result_json TEXT DEFAULT ''")
        conn.commit()


def save_run(
    agent: str,
    title: str,
    payload: Dict[str, Any],
    summary: str,
    mode: str,
    result: Optional[Dict[str, Any]] = None,
    db_path: Path = DB_PATH,
) -> int:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    res_str = json.dumps(result, ensure_ascii=False) if result is not None else ""
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO run_history(agent, title, payload_json, summary, mode, created_at, result_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (agent, title[:120], json.dumps(payload, ensure_ascii=False), summary[:240], mode, ts, res_str),
        )
        conn.commit()
        return int(cur.lastrowid)


def list_runs(limit: int = 18, db_path: Path = DB_PATH) -> list[Dict[str, Any]]:
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        cols = {row[1] for row in conn.execute("PRAGMA table_info(run_history)").fetchall()}
        has_col = "result_json" in cols
        sql = (
            "SELECT id, agent, title, summary, mode, created_at, (CASE WHEN length(COALESCE(result_json,'')) > 2 THEN 1 ELSE 0 END) AS has_result "
            "FROM run_history ORDER BY id DESC LIMIT ?"
            if has_col
            else "SELECT id, agent, title, summary, mode, created_at, 0 AS has_result FROM run_history ORDER BY id DESC LIMIT ?"
        )
        rows = conn.execute(sql, (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_run(run_id: int, db_path: Path = DB_PATH) -> Optional[Dict[str, Any]]:
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT id, agent, title, payload_json, summary, mode, created_at, COALESCE(result_json, '') AS result_json "
            "FROM run_history WHERE id = ?",
            (run_id,),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    try:
        item["payload"] = json.loads(item.pop("payload_json") or "{}")
    except json.JSONDecodeError:
        item["payload"] = {}
    raw_res = item.pop("result_json", "")
    try:
        item["result"] = json.loads(raw_res) if raw_res else None
    except json.JSONDecodeError:
        item["result"] = None
    return item


def delete_run(run_id: int, db_path: Path = DB_PATH) -> bool:
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute("DELETE FROM run_history WHERE id = ?", (run_id,))
        conn.commit()
        return cur.rowcount > 0


def clear_runs(db_path: Path = DB_PATH) -> int:
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute("DELETE FROM run_history")
        conn.commit()
        return cur.rowcount


def _truthy(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() in ("1", "true", "yes", "on")


def dispatch_api(
    method: str,
    path: str,
    query: Dict[str, list[str]],
    body: Dict[str, Any],
    db_path: Path = DB_PATH,
) -> tuple[int, Dict[str, Any]]:
    llm_info = get_llm_status()

    if method == "GET" and path == "/api/health":
        intel = analyze_intelligence(limit=1, use_llm=False)
        return 200, {
            "status": "ok",
            "app": "PulseMKT · 4-in-1 AI Marketing Agent Studio",
            "version": "3.2.0",
            "llm": llm_info,
            "intel_records": intel["total_dataset"],
            "intel_rich_records": intel["rich_dataset"],
            "intel_transcribed_records": intel["transcribed_dataset"],
            "intel_total_chars": intel["total_chars"],
            "intel_source": intel["source"],
        }

    if method == "GET" and path == "/api/presets":
        return 200, {
            "presets": PRESETS,
            "quick_examples": QUICK_EXAMPLES,
            "content_examples": CONTENT_EXAMPLES,
            "roi_presets": ROI_PRESETS,
        }

    if method == "GET" and path == "/api/history":
        return 200, {"items": list_runs(limit=20, db_path=db_path)}

    if method == "POST" and path == "/api/history/clear":
        removed = clear_runs(db_path=db_path)
        return 200, {"cleared": removed}

    m_hist = re.fullmatch(r"/api/history/(\d+)", path)
    if m_hist:
        rid = int(m_hist.group(1))
        if method == "GET":
            item = get_run(rid, db_path=db_path)
            if not item:
                return 404, {"error": f"History record #{rid} not found"}
            return 200, item
        if method == "DELETE":
            ok = delete_run(rid, db_path=db_path)
            return (200, {"deleted": rid}) if ok else (404, {"error": f"History record #{rid} not found"})

    m_case = re.fullmatch(r"/api/cases/([^/]+)", path)
    if m_case and method == "GET":
        cid = unquote(m_case.group(1))
        detail = get_case_detail(cid)
        if not detail:
            return 404, {"error": f"Case '{cid}' not found"}
        return 200, detail

    if method == "POST" and path == "/api/intel/rescan":
        summary = ingest_data_dir(DATA_DIR, SNAPSHOT_PATH)
        return 200, {"status": "ok", **summary}

    if method == "GET" and path == "/api/intel":
        q = (query.get("q") or [""])[0]
        sector = (query.get("sector") or query.get("author") or ["ALL"])[0]
        sort = (query.get("sort") or ["score"])[0]
        only_rich = _truthy((query.get("only_rich") or ["0"])[0])
        use_llm = _truthy((query.get("use_llm") or ["0"])[0])
        try:
            limit = max(1, min(48, int((query.get("limit") or ["12"])[0])))
        except ValueError:
            limit = 12
        result = analyze_intelligence(
            query=q,
            sector=sector,
            limit=limit,
            sort=sort,
            only_rich=only_rich,
            use_llm=use_llm,
        )
        if use_llm and _truthy((query.get("save") or ["1"])[0]):
            title = f"案例洞察 · {q or sector}"
            save_run("intel", title, {"q": q, "sector": sector, "sort": sort}, result.get("synthesis") or title, result["mode"], result=result, db_path=db_path)
        return 200, result

    if method == "POST" and path == "/api/campaign/prepare":
        use_llm = _truthy(body.get("use_llm", True))
        return 200, prepare_campaign_brief(body, use_llm=use_llm)

    if method == "POST" and path == "/api/campaign":
        use_llm = _truthy(body.get("use_llm"))
        result = generate_campaign_plan(body, use_llm=use_llm)
        if body.get("save", True) is not False:
            save_run(
                "campaign",
                f"{result['brand']} · ¥{result['budget_wan']}万方案",
                body,
                result["big_idea"],
                result["mode"],
                result=result,
                db_path=db_path,
            )
        return 200, result

    if method == "POST" and path == "/api/content/prepare":
        use_llm = _truthy(body.get("use_llm", True))
        return 200, prepare_content_brief(body, use_llm=use_llm)

    if method == "POST" and path == "/api/content":
        use_llm = _truthy(body.get("use_llm"))
        result = generate_content_pack(body, use_llm=use_llm)
        if body.get("save", True) is not False:
            save_run(
                "content",
                f"{result['product']} · 全域双语内容包",
                body,
                result["xiaohongshu"]["ab_titles"][0]["title"],
                result["mode"],
                result=result,
                db_path=db_path,
            )
        return 200, result

    if method == "POST" and path == "/api/roi":
        use_llm = _truthy(body.get("use_llm"))
        result = evaluate_roi(body, use_llm=use_llm)
        m = result["metrics"]
        if body.get("save", True) is not False:
            prefix = f"{result['product_context']} · " if result.get("product_context") else ""
            save_run(
                "roi",
                f"{prefix}客单¥{m['price']} · 贡献利润¥{m['unit_contribution']}",
                body,
                f"{result['verdict']}（贡献率 {m['contribution_margin_pct']}%，回本 {m['breakeven_orders'] or '∞'} 单）",
                result["mode"],
                result=result,
                db_path=db_path,
            )
        return 200, result

    return 404, {"error": f"Unknown endpoint: {method} {path}"}


def make_handler(db_path: Path = DB_PATH):
    class PulseHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def _send_json(self, status: int, data: Dict[str, Any]) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _serve_static(self, rel_path: str) -> None:
            target = (STATIC_DIR / (rel_path.lstrip("/") or "index.html")).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND, "File not found")
                return
            mime, _ = mimetypes.guess_type(str(target))
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            ct = (
                f"{mime or 'application/octet-stream'}; charset=utf-8"
                if (mime or "").startswith("text/") or mime == "application/javascript"
                else (mime or "application/octet-stream")
            )
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/"):
                status, data = dispatch_api("GET", parsed.path, parse_qs(parsed.query), {}, db_path=db_path)
                self._send_json(status, data)
            else:
                self._serve_static("index.html" if parsed.path in ("", "/") else parsed.path)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8")) if raw else {}
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Invalid JSON body"})
                return
            status, data = dispatch_api("POST", parsed.path, parse_qs(parsed.query), body, db_path=db_path)
            self._send_json(status, data)

        def do_DELETE(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path.startswith("/api/"):
                status, data = dispatch_api("DELETE", parsed.path, parse_qs(parsed.query), {}, db_path=db_path)
                self._send_json(status, data)
            else:
                self._send_json(405, {"error": "Method not allowed"})

    return PulseHandler


def main() -> None:
    ap = argparse.ArgumentParser(description="PulseMKT v3 · 4 合 1 AI 整合营销智能体工作台")
    ap.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1，局域网共享可设 0.0.0.0）")
    ap.add_argument("--port", type=int, default=8790, help="监听端口（默认 8790）")
    ap.add_argument("--open", action="store_true", help="启动后自动在默认浏览器打开工作台")
    args = ap.parse_args()

    init_db(DB_PATH)
    snap_n = export_compact_snapshot()
    llm_info = get_llm_status()
    open_host = "127.0.0.1" if args.host in ("0.0.0.0", "::", "") else args.host
    url = f"http://{open_host}:{args.port}"
    print(f"[PulseMKT] Real sample library: {snap_n} records @ {SNAPSHOT_PATH}")
    print(f"[PulseMKT] LLM engine: {llm_info['provider']} ({llm_info['model']})")
    print(f"[PulseMKT] Starting standalone 4-Agent marketing studio at http://{args.host}:{args.port}")
    server = ReusableThreadingHTTPServer((args.host, args.port), make_handler(DB_PATH))
    if args.open:
        timer = threading.Timer(0.4, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[PulseMKT] Server stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
