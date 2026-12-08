"""PulseMKT core engine and API unit tests."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.campaign import _normalize_budget_rows, generate_campaign_plan, prepare_campaign_brief
from engine.content import generate_content_pack, prepare_content_brief
from engine.ingest import ingest_data_dir
from engine.intel import analyze_intelligence, retrieve_relevant_samples
from engine.roi import evaluate_roi
from server import dispatch_api, init_db


def test_intel_and_rag_work_with_or_without_local_kb(tmp_path: Path):
    # 1) Custom synthetic snapshot works cleanly regardless of local data folder
    snap = tmp_path / "sample_kb.json"
    snap.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "source": "pulsemkt_strategy_kb",
                "count": 1,
                "rich_count": 1,
                "transcribed_count": 1,
                "total_chars": 120,
                "sectors": {"服饰与运动户外": 1},
                "records": [
                    {
                        "id": "CASE-001",
                        "date": "2026-05-01",
                        "sector": "服饰与运动户外",
                        "title": "瑜伽垫品类 · 防滑护膝 / 居家健身 / 真实实测 / 口碑复购",
                        "tags": ["瑜伽垫", "居家健身", "防滑", "护膝", "小红书种草"],
                        "ref_score": 88,
                        "quality_tier": "S 级标杆案例",
                        "abstract": "围绕居家健身场景的防滑与护膝痛点，通过达人暴汗实测建立自然搜索口碑。",
                        "chapters": [{"title": "场景痛点切入", "detail": "聚焦居家跟练打滑硌膝盖问题", "points": []}],
                        "has_transcript": True,
                        "transcript": "通过真实场景测评替代纯参数展示，显著提升转化率与自然复购。",
                        "full_content": "围绕居家健身场景的防滑与护膝痛点，通过达人暴汗实测建立自然搜索口碑。",
                        "content_chars": 120,
                        "has_rich_content": True,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    res = analyze_intelligence(query="防滑", snapshot_path=snap)
    assert res["total_dataset"] == 1
    assert res["matched_count"] == 1
    assert res["samples"][0]["id"] == "CASE-001"

    hits = retrieve_relevant_samples("99元防滑护膝瑜伽垫 居家健身", limit=3, snapshot_path=snap)
    assert len(hits) == 1
    assert hits[0]["id"] == "CASE-001"


def test_ingest_safety_guard_preserves_existing_snapshot(tmp_path: Path):
    empty_dir = tmp_path / "empty_data"
    empty_dir.mkdir()
    snap = tmp_path / "brand_intel_snapshot.json"
    snap.write_text(
        json.dumps({"schema_version": 3, "count": 2, "rich_count": 2, "records": [{"id": "CASE-001"}, {"id": "CASE-002"}]}),
        encoding="utf-8",
    )
    summary = ingest_data_dir(data_dir=empty_dir, out_path=snap, media_index_path=tmp_path / ".media_index.json")
    assert summary["total_cases"] == 2
    assert len(json.loads(snap.read_text(encoding="utf-8"))["records"]) == 2


def test_campaign_prepare_and_generate_local_plan():
    prep = prepare_campaign_brief(
        {"raw_prompt": "我卖一款99元防滑护膝瑜伽垫，预算5万，想在小红书和抖音卖给居家健身女生"},
        use_llm=False,
    )
    assert prep["brief"]["budget_wan"] == 5.0
    plan = generate_campaign_plan(
        {
            "raw_prompt": "99元防滑护膝瑜伽垫，预算5万",
            "brand": "防滑护膝瑜伽垫",
            "budget_wan": 5,
            "audience": "居家跟练上班族女生",
            "usp": "双面防滑 + 10mm 护膝无异味",
        },
        use_llm=False,
    )
    assert plan["budget_wan"] == 5.0
    assert len(plan["budget_rows"]) >= 3
    assert abs(sum(r["ratio_pct"] for r in plan["budget_rows"]) - 100) <= 1
    assert len(plan["markdown"]) > 100


def test_campaign_budget_normalization_balances_to_100():
    rows = _normalize_budget_rows(
        [
            {"item": "达人种草", "ratio_pct": 50, "note": "测评"},
            {"item": "精准投流", "ratio_pct": 30, "note": "放量"},
            {"item": "备用金", "ratio_pct": 10, "note": "兜底"},
        ],
        budget_wan=10.0,
    )
    assert sum(r["ratio_pct"] for r in rows) == 100
    assert round(sum(r["amount_wan"] for r in rows), 2) == 10.0


def test_content_prepare_and_generate_bilingual_pack():
    prep = prepare_content_brief(
        {"raw_prompt": "给99元防滑瑜伽垫写小红书文案，卖点是出汗不打滑、护膝无异味"},
        use_llm=False,
    )
    assert prep["brief"]["product"]
    pack = generate_content_pack(
        {
            "product": "防滑护膝瑜伽垫（99元）",
            "features": "双面防滑, 10mm 护膝, 环保无异味",
            "scenario": "居家跟练帕梅拉",
            "tone": "真诚分享",
        },
        use_llm=False,
    )
    assert len(pack["xiaohongshu"]["ab_titles"]) >= 2
    assert len(pack["douyin_storyboard"]) >= 3
    assert len(pack["global_english"]["amazon_bullets"]) >= 2


def test_roi_unit_economics_exact_math():
    res = evaluate_roi(
        {
            "product_context": "防滑护膝瑜伽垫",
            "price": 100,
            "cogs": 30,
            "fulfillment": 10,
            "platform_rate": 5,
            "refund_rate": 5,
            "cac": 20,
            "fixed_cost": 3000,
            "ad_budget": 10000,
        },
        use_llm=False,
    )
    m = res["metrics"]
    assert m["gross_margin_before_ad"] == 50.0
    assert m["unit_contribution"] == 30.0
    assert m["max_affordable_cac"] == 30.0
    assert m["breakeven_orders"] == 100
    assert m["est_orders"] == 500


def test_api_history_and_clear(tmp_path: Path):
    db = tmp_path / "test.db"
    init_db(db)
    code, health = dispatch_api("GET", "/api/health", {}, {}, db_path=db)
    assert code == 200 and health["status"] == "ok"

    code, _ = dispatch_api("POST", "/api/roi", {}, {"price": 99, "cogs": 28, "cac": 20, "use_llm": False}, db_path=db)
    assert code == 200

    code, hist = dispatch_api("GET", "/api/history", {}, {}, db_path=db)
    assert code == 200 and len(hist["items"]) == 1

    code, cleared = dispatch_api("POST", "/api/history/clear", {}, {}, db_path=db)
    assert code == 200 and cleared["cleared"] == 1

    code, hist2 = dispatch_api("GET", "/api/history", {}, {}, db_path=db)
    assert code == 200 and len(hist2["items"]) == 0
