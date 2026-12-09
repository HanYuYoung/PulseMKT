"""PulseMKT — 内部商业策略案例智库 & 全文 RAG 检索引擎

数据来源：
- `data/brand_intel_snapshot.json`（内部商业案例库，按 7 大行业赛道归档，含核心摘要、分模块拆解要点、完整实录文本与策略参考评级）

核心能力：
- 全文检索（覆盖标题 + 标签 + 核心洞察 + 所有拆解要点 + 完整实录），支持按行业赛道、策略参考指数、拆解深度、收录时间筛选
- 面向 Campaign / Content 智能体的深度 RAG 检索：把高相关标杆案例的核心打法注入 DeepSeek
- 单篇案例完整拆解详情读取
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.ingest import (
    DATA_DIR,
    MAX_CORE_TAGS,
    MAX_SEARCH_TERMS,
    SNAPSHOT_PATH,
    TAG_BLOCKLIST,
    ingest_data_dir,
    is_junk_tag,
    normalize_tag_text,
)
from engine.llm_bridge import call_json_llm, get_llm_status

HOOK_PATTERNS = [
    ("品牌方法论型", ["品牌", "定位", "营销", "战略", "心智", "溢价", "差异化", "定价", "品类", "增长", "流量", "爆品", "渠道", "复购", "护城河", "私域", "白牌", "供应链"]),
    ("案例拆解型", ["案例", "拆解", "海底捞", "胖东来", "瑞幸", "泡泡玛特", "苹果", "耐克", "星巴克", "霸王茶姬", "小米", "农夫山泉", "蜜雪", "山姆", "优衣库", "lululemon", "拉夫劳伦", "始祖鸟", "蕉下", "亚朵", "喜茶", "珀莱雅", "老乡鸡", "库迪", "西贝", "三号椰", "山下有松", "无印良品", "muji", "韩束"]),
    ("反常识/痛点型", ["别再", "不要", "为什么", "真相", "底层", "陷阱", "错了", "其实", "根本", "难怪", "死", "困住", "痛点", "套路", "贵", "卖不动", "劝退", "误区", "杀死"]),
    ("情绪共鸣型", ["情绪", "共情", "治愈", "人生", "孤独", "松弛", "女性", "年轻人", "人性", "认同", "故事", "态度", "体验"]),
    ("数字/清单型", ["3个", "5个", "10个", "三步", "四大", "第一", "100", "90%", "亿", "千万", "百万", "30%", "40%", "600家", "8621"]),
]

STOP_TAGS = set(TAG_BLOCKLIST)

QUERY_STOP_TERMS = {
    "我们", "你们", "他们", "这个", "那个", "什么", "怎么", "如何", "可以", "一个", "一款",
    "希望", "想要", "主要", "通过", "进行", "或者", "以及", "还是", "就是", "但是", "因为",
    "所以", "如果", "品牌", "营销", "策划", "方案", "活动", "产品", "推广", "打法", "案例",
    "思路", "策略", "公司", "市场", "预算", "人群", "卖点", "文案", "需要", "帮我", "一下",
}

DOMAIN_EXPANSIONS: Dict[str, List[str]] = {
    "瑜伽": ["运动", "健身", "lululemon", "生活方式", "女性", "护城河", "差异化", "复购", "健身房"],
    "运动": ["耐克", "lululemon", "始祖鸟", "户外", "健身房", "凯乐石", "迪桑特", "社群", "差异化"],
    "户外": ["始祖鸟", "凯乐石", "冲锋衣", "高端户外", "攀登", "直营", "专业装备", "迪桑特"],
    "冲锋衣": ["始祖鸟", "凯乐石", "高端户外", "户外品牌", "防风防水", "专业装备"],
    "健身": ["运动", "健身房", "lululemon", "生活方式", "社群", "复购", "白牌"],
    "咖啡": ["瑞幸", "库迪", "星巴克", "GAGA", "三立方", "精工咖啡", "GridCoffee", "皮爷咖啡", "精品咖啡", "复购", "定价"],
    "饮品": ["农夫山泉", "瑞幸", "霸王茶姬", "蜜雪", "喜茶", "三号椰", "茶饮", "渠道", "爆品"],
    "茶饮": ["茶颜悦色", "蜜雪冰城", "茉莉奶白", "喜茶", "霸王茶姬", "新茶饮", "联名", "出海"],
    "奶茶": ["喜茶", "霸王茶姬", "蜜雪", "茶颜悦色", "茉莉奶白", "茶饮", "联名", "供应链"],
    "快消": ["农夫山泉", "蜜雪", "瑞幸", "渠道", "复购", "爆品", "流量", "便利店", "货架"],
    "美妆": ["珀莱雅", "韩束", "卡姿兰", "美妆", "护肤", "投流", "内容种草", "共情", "半亩花田"],
    "护肤": ["珀莱雅", "谷雨", "可复美", "修丽可", "功效护肤", "成分党", "敏感肌", "半亩花田"],
    "防晒": ["蜜丝婷", "防晒霜", "防晒品类", "敏感肌", "功效护肤", "小红书种草"],
    "口红": ["卡姿兰", "平价彩妆", "大众彩妆", "国货彩妆", "Z世代", "唇釉"],
    "服装": ["服饰", "优衣库", "lululemon", "始祖鸟", "美力城", "护城河", "定位", "复购"],
    "箱包": ["山下有松", "古良吉吉", "裘真", "轻奢", "包袋", "国货"],
    "餐饮": ["海底捞", "呷哺呷哺", "老乡鸡", "西贝", "猪脚饭", "服务", "符号", "加盟"],
    "火锅": ["海底捞", "呷哺呷哺", "餐饮连锁", "翻台率", "服务差异化", "会员复购"],
    "酒店": ["亚朵", "青旅", "民宿", "体验", "人性", "场景"],
    "科技": ["苹果", "小米", "差异化", "爆品", "心智", "定位", "品类", "定价"],
    "出海": ["苹果", "蜜雪冰城", "全球扩张", "本土化", "溢价", "差异化", "内容", "定位"],
    "白牌": ["白牌", "白牌转型", "白牌升级", "低成本", "没预算", "差异化", "定价", "货架"],
    "冷启动": ["白牌", "低成本", "没预算", "种子用户", "认知战", "内容种草", "单点突破"],
    "私域": ["私域运营", "会员复购", "信任背书", "留存", "社群运营"],
}


def _classify_hooks(text: str) -> List[str]:
    matched = []
    low = text.lower()
    for label, kws in HOOK_PATTERNS:
        if any(k.lower() in low for k in kws):
            matched.append(label)
    return matched or ["场景叙事型"]


def _normalize_record(r: Dict[str, Any], idx: int) -> Dict[str, Any]:
    title = str(r.get("title") or "").strip() or f"商业案例 #{idx + 1}"
    sector = str(r.get("sector") or "品牌定位与增长方法论").strip()

    tags: List[str] = []
    seen_t = set()
    for raw_t in r.get("tags") or []:
        t = normalize_tag_text(raw_t)
        tl = t.lower()
        if not t or tl in seen_t or is_junk_tag(t, is_prefix=(len(tags) == 0)):
            continue
        tags.append(t)
        seen_t.add(tl)
        if len(tags) >= MAX_CORE_TAGS:
            break

    search_terms: List[str] = []
    seen_st = set(seen_t)
    for raw_st in r.get("search_terms") or []:
        st = normalize_tag_text(raw_st)
        stl = st.lower()
        if not st or stl in seen_st or is_junk_tag(st):
            continue
        search_terms.append(st)
        seen_st.add(stl)
        if len(search_terms) >= MAX_SEARCH_TERMS:
            break

    abstract = str(r.get("abstract") or "").strip()
    chapters = r.get("chapters") if isinstance(r.get("chapters"), list) else []
    transcript = str(r.get("transcript") or "").strip()
    full_content = str(r.get("full_content") or "").strip()
    content_chars = int(r.get("content_chars") or len(full_content))
    has_rich = bool(r.get("has_rich_content")) or content_chars >= 40
    ref_score = int(r.get("ref_score") or 60)
    quality_tier = str(r.get("quality_tier") or ("S 级标杆案例" if ref_score >= 78 else ("A 级精选案例" if ref_score >= 62 else "B 级实战参考")))

    hooks = _classify_hooks(title + " " + " ".join(tags) + " " + " ".join(search_terms) + " " + abstract)

    return {
        "id": str(r.get("id") or f"CASE-{idx + 1:03d}"),
        "date": str(r.get("date") or ""),
        "sector": sector,
        "title": title,
        "tags": tags,
        "search_terms": search_terms,
        "hooks": hooks,
        "ref_score": ref_score,
        "quality_tier": quality_tier,
        "abstract": abstract,
        "chapters": chapters,
        "chapters_count": len(chapters),
        "has_transcript": bool(transcript),
        "transcript": transcript,
        "full_content": full_content,
        "content_chars": content_chars,
        "has_rich_content": has_rich,
    }


def load_records(snapshot_path: Path = SNAPSHOT_PATH) -> Tuple[List[Dict[str, Any]], str]:
    if snapshot_path.exists():
        data = json.loads(snapshot_path.read_text(encoding="utf-8"))
        return data.get("records", []), "pulsemkt_strategy_kb"
    if any(DATA_DIR.rglob("*_data.json")):
        ingest_data_dir(DATA_DIR, snapshot_path)
        if snapshot_path.exists():
            data = json.loads(snapshot_path.read_text(encoding="utf-8"))
            return data.get("records", []), "pulsemkt_strategy_kb"
    return [], "empty"


def export_compact_snapshot(out_path: Path = SNAPSHOT_PATH) -> int:
    if out_path.exists():
        try:
            data = json.loads(out_path.read_text(encoding="utf-8"))
            if data.get("schema_version", 1) >= 3 and data.get("records"):
                return len(data["records"])
        except Exception:
            pass
    if any(DATA_DIR.rglob("*_data.json")):
        summary = ingest_data_dir(DATA_DIR, out_path)
        return int(summary.get("total_cases") or 0)
    rows, _ = load_records(out_path)
    return len(rows)


def get_case_detail(case_id: str, snapshot_path: Path = SNAPSHOT_PATH) -> Optional[Dict[str, Any]]:
    records, _ = load_records(snapshot_path)
    target = str(case_id or "").strip()
    for idx, raw in enumerate(records):
        rid = str(raw.get("id") or f"CASE-{idx + 1:03d}")
        if rid == target:
            return _normalize_record(raw, idx)
    return None


def _extract_query_terms(context_text: str) -> Tuple[List[str], List[str]]:
    text = (context_text or "").lower()
    cleaned = re.sub(r"[^\w\u4e00-\u9fff]+", " ", text)
    raw_tokens = [t.strip() for t in cleaned.split() if len(t.strip()) >= 2]

    direct_terms: List[str] = []
    for tok in raw_tokens:
        if tok not in QUERY_STOP_TERMS and tok not in direct_terms:
            direct_terms.append(tok)

    # Extract pure Chinese spans (splitting away digits/English like "199元敏感肌防晒霜" -> "元敏感肌防晒霜")
    for span in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        if span not in QUERY_STOP_TERMS and span not in direct_terms and len(span) <= 6:
            direct_terms.append(span)
        if len(span) >= 3:
            for n in (4, 3, 2):
                if len(span) < n:
                    continue
                for i in range(0, min(len(span) - n + 1, 14)):
                    sub = span[i : i + n]
                    if sub not in QUERY_STOP_TERMS and sub not in direct_terms:
                        direct_terms.append(sub)

    # Longer specific phrases take precedence so shorter overlapping 2-char sub-ngrams don't double-count
    direct_terms.sort(key=len, reverse=True)

    expanded_terms: List[str] = []
    for trigger, syns in DOMAIN_EXPANSIONS.items():
        if trigger in text:
            for s in syns:
                if s not in expanded_terms and s not in direct_terms:
                    expanded_terms.append(s)

    return direct_terms[:40], expanded_terms[:22]


def _make_rag_excerpt(rec: Dict[str, Any], max_chars: int = 500) -> str:
    parts: List[str] = []
    if rec["abstract"]:
        parts.append(f"核心洞察：{rec['abstract']}")
    for ch in rec["chapters"]:
        if sum(len(p) for p in parts) >= max_chars:
            break
        title = ch.get("title") or ""
        detail = ch.get("detail") or ""
        pts = ch.get("points") or []
        if detail:
            parts.append(f"[{title}] {detail}")
        elif pts:
            pt_summary = "；".join(
                f"{p.get('title','')}({p.get('detail','')[:75]})" if p.get("detail") else str(p.get("title") or "")
                for p in pts[:3]
            )
            parts.append(f"[{title}] {pt_summary}")
        elif title:
            parts.append(f"[{title}]")
    if not parts and rec["transcript"]:
        parts.append(rec["transcript"][:max_chars])
    text = "\n".join(parts).strip() or rec["title"]
    return text[:max_chars] + ("…" if len(text) > max_chars else "")


def retrieve_relevant_samples(
    context_text: str,
    limit: int = 5,
    snapshot_path: Path = SNAPSHOT_PATH,
) -> List[Dict[str, Any]]:
    """Full-content RAG retrieval over PulseMKT internal brand case KB."""
    raw_records, _ = load_records(snapshot_path)
    if not raw_records:
        return []

    direct_terms, expanded_terms = _extract_query_terms(context_text)
    scored: List[Tuple[float, Dict[str, Any]]] = []

    for idx, raw in enumerate(raw_records):
        rec = _normalize_record(raw, idx)
        title_hay = (rec["title"] + " " + " ".join(rec["tags"])).lower()
        search_hay = " ".join(rec.get("search_terms") or []).lower()
        body_hay = (rec["abstract"] + " " + rec["full_content"]).lower()
        sector_hay = rec["sector"].lower()

        score = 0.0
        reasons: List[str] = []
        matched_direct: List[str] = []

        for term in direct_terms:
            if len(term) <= 3 and any(term in mt and len(mt) > len(term) for mt in matched_direct):
                continue
            if term in title_hay:
                score += 5.2 if len(term) >= 3 else 2.8
                matched_direct.append(term)
                if len(reasons) < 4:
                    reasons.append(term)
            elif term in search_hay:
                score += 3.8 if len(term) >= 3 else 2.1
                matched_direct.append(term)
                if len(reasons) < 4:
                    reasons.append(term)
            elif term in body_hay:
                score += 2.8 if len(term) >= 3 else 1.5
                matched_direct.append(term)
                if len(reasons) < 4:
                    reasons.append(f"要点:{term}")
            elif term in sector_hay:
                score += 1.2
                matched_direct.append(term)

        for term in expanded_terms:
            tl = term.lower()
            if tl in title_hay:
                score += 2.2
                if len(reasons) < 4:
                    reasons.append(f"行业关联:{term}")
            elif tl in search_hay:
                score += 1.6
                if len(reasons) < 4:
                    reasons.append(f"行业关联:{term}")
            elif tl in body_hay:
                score += 1.0
                if len(reasons) < 4:
                    reasons.append(f"行业关联:{term}")

        if rec["has_rich_content"]:
            score += 2.4 + min(1.4, rec["content_chars"] / 900.0)
        score += (rec["ref_score"] / 100.0) * 2.0

        scored.append((
            score,
            {
                "id": rec["id"],
                "date": rec["date"],
                "sector": rec["sector"],
                "title": rec["title"],
                "abstract": rec["abstract"],
                "rag_excerpt": _make_rag_excerpt(rec, max_chars=500),
                "chapters_count": rec["chapters_count"],
                "content_chars": rec["content_chars"],
                "has_rich_content": rec["has_rich_content"],
                "has_transcript": rec["has_transcript"],
                "ref_score": rec["ref_score"],
                "quality_tier": rec["quality_tier"],
                "tags": rec["tags"][:MAX_CORE_TAGS],
                "hooks": rec["hooks"],
                "match_reason": "、".join(reasons) if reasons else "高参考度品牌增长标杆",
            },
        ))

    scored.sort(key=lambda x: (x[0], x[1]["ref_score"], x[1]["content_chars"]), reverse=True)

    picked: List[Dict[str, Any]] = []
    seen_titles = set()
    for _, item in scored:
        if len(picked) >= limit:
            break
        if item["title"] in seen_titles:
            continue
        seen_titles.add(item["title"])
        picked.append(item)

    return picked


def _fallback_ideas(
    query: str,
    sector: str,
    top_hooks: List[Dict[str, Any]],
    top_tags: List[Dict[str, Any]],
    samples: List[Dict[str, Any]],
) -> Tuple[str, List[Dict[str, str]]]:
    focus = query.strip() or (sector if sector and sector != "ALL" else "消费品牌增长策略")
    h1 = top_hooks[0]["name"] if top_hooks else "品牌方法论型"
    h2 = top_hooks[1]["name"] if len(top_hooks) > 1 else "案例拆解型"
    tag_preview = "、".join(f"#{t['tag']}" for t in top_tags[:4]) or "#品牌拆解、#品牌营销"
    top_case = samples[0] if samples else None
    top_ref = f"[{top_case['id']}]《{top_case['title'][:28]}》" if top_case else "标杆品牌案例"

    synthesis = (
        f"当前为本地规律概览（点击「DeepSeek 深度洞察拆解」可基于这批案例实时生成定制策略）："
        f"命中案例中「{h1}」与「{h2}」占比最高，核心聚焦 {tag_preview}，代表案例如 {top_ref}。"
    )
    ideas = [
        {
            "angle": f"{h2} · 标杆模式复用",
            "headline": f"拆解「{focus}」突围的底层打法：为什么同行在卷价格战，标杆品牌却能稳住高复购？",
            "format": "品牌策略复盘报告 / 深度拆解内容",
            "why": "借鉴 S 级标杆案例的“反常识切入 + 底层归因”逻辑，强化专业信任度。",
            "inspired_by": top_ref,
            "case_id": top_case["id"] if top_case else "",
        },
        {
            "angle": "痛点纠偏 · 避坑清单",
            "headline": f"操盘「{focus}」最容易踩的 3 个误区：如何把有限预算砸在最有杠杆的单个触点？",
            "format": "对比长图 / 短视频痛点拆解",
            "why": f"围绕高频标签 {tag_preview}，先指出行业惯性误区再给可执行替代方案。",
            "inspired_by": f"[{samples[1]['id']}]《{samples[1]['title'][:28]}》" if len(samples) > 1 else top_ref,
            "case_id": samples[1]["id"] if len(samples) > 1 else (top_case["id"] if top_case else ""),
        },
        {
            "angle": "场景翻译 · 心智占位",
            "headline": f"不讲虚参数：从「{focus}」高频场景切入，怎样用一句话占领消费者心智？",
            "format": "场景化内容矩阵 + 视觉主钩子",
            "why": "把抽象卖点翻译成消费者一眼能懂的具体场景痛点，降低决策摩擦。",
            "inspired_by": f"[{samples[2]['id']}]《{samples[2]['title'][:28]}》" if len(samples) > 2 else top_ref,
            "case_id": samples[2]["id"] if len(samples) > 2 else (top_case["id"] if top_case else ""),
        },
    ]
    return synthesis, ideas


def _synthesize_ideas_with_llm(
    query: str,
    sector: str,
    matched_count: int,
    top_hooks: List[Dict[str, Any]],
    top_tags: List[Dict[str, Any]],
    samples: List[Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    sample_blocks = []
    for s in samples[:8]:
        excerpt = (s.get("abstract") or s.get("full_content") or s["title"])[:280]
        sample_blocks.append(
            f"- [{s['id']} | {s['sector']} | {s['quality_tier']}] 《{s['title']}》\n  案例要点：{excerpt}"
        )
    sample_lines = "\n".join(sample_blocks)
    hook_summary = "，".join(f"{h['name']}({h['ratio']}%)" for h in top_hooks[:5])
    tag_summary = "、".join(f"#{t['tag']}({t['count']})" for t in top_tags[:10])

    sys_prompt = (
        "你是 PulseMKT 首席商业策略顾问。下方为你提供了内部商业案例智库中检索出的标杆品牌案例与核心拆解要点。"
        "请深度提炼这些案例中的共性商业规律，并产出 3 条紧扣当前主题的原创营销策略与爆款选题方向。\n"
        "【保密与表达规范】严禁提及任何外部短视频平台、博主、解说视频或个人账号名称，请全部以内部行业研究和品牌案例库视角专业表述。\n"
        "只输出合法 JSON 对象，字段严格如下：\n"
        "{\n"
        '  "synthesis": "100-160字，深度提炼这批案例的共性打法（具体提到案例中的品牌做法与商业逻辑）",\n'
        '  "recommended_ideas": [\n'
        "    {\n"
        '      "angle": "策略切入角度",\n'
        '      "headline": "极具吸引力的具体命题/内容标题（20-40字）",\n'
        '      "format": "建议落地载体与结构",\n'
        '      "why": "底层转化/传播逻辑（60字以内）",\n'
        '      "inspired_by": "引用上方内部案例编号与品牌打法（如：CASE-001 差异化单点突破思路）"\n'
        "    }\n"
        "  ]\n"
        "}"
    )
    user_prompt = (
        f"检索主题：{query or '（全库标杆商业案例）'}\n"
        f"筛选行业赛道：{sector}\n"
        f"命中案例数：{matched_count}\n"
        f"结构分布：{hook_summary}\n"
        f"高频标签：{tag_summary}\n\n"
        f"内部商业案例智库精选条目：\n{sample_lines}\n\n"
        "请输出 JSON，recommended_ideas 恰好包含 3 条高质量、差异化的策略与选题方向。"
    )
    return call_json_llm(sys_prompt, user_prompt, timeout=50, max_tokens=1600, temperature=0.7)


def analyze_intelligence(
    query: str = "",
    sector: str = "ALL",
    limit: int = 12,
    sort: str = "score",
    only_rich: bool = False,
    use_llm: bool = False,
    snapshot_path: Path = SNAPSHOT_PATH,
) -> Dict[str, Any]:
    raw_records, source = load_records(snapshot_path)
    normalized = [_normalize_record(r, i) for i, r in enumerate(raw_records)]

    sector_counter: Counter[str] = Counter(r["sector"] for r in normalized)
    rich_dataset = sum(1 for r in normalized if r["has_rich_content"])
    transcribed_dataset = sum(1 for r in normalized if r["has_transcript"])
    total_chars = sum(r["content_chars"] for r in normalized)

    hook_counter: Counter[str] = Counter()
    tag_counter: Counter[str] = Counter()

    filtered: List[Dict[str, Any]] = []
    q = (query or "").strip().lower()

    for rec in normalized:
        if sector != "ALL" and rec["sector"] != sector:
            continue
        if only_rich and not rec["has_rich_content"]:
            continue
        if q:
            hay = (
                rec["id"]
                + " "
                + rec["sector"]
                + " "
                + rec["title"]
                + " "
                + " ".join(rec["tags"])
                + " "
                + " ".join(rec.get("search_terms") or [])
                + " "
                + " ".join(rec["hooks"])
                + " "
                + rec["abstract"]
                + " "
                + rec["full_content"]
            ).lower()
            if q not in hay:
                continue

        for h in rec["hooks"]:
            hook_counter[h] += 1
        for t in rec["tags"]:
            if t not in STOP_TAGS and t.lower() not in STOP_TAGS and len(t) <= 14:
                tag_counter[t] += 1

        filtered.append(rec)

    if sort == "date":
        filtered.sort(key=lambda x: (x["date"], x["ref_score"]), reverse=True)
    elif sort == "rich":
        filtered.sort(key=lambda x: (x["content_chars"], x["ref_score"]), reverse=True)
    else:
        filtered.sort(key=lambda x: (x["ref_score"], x["content_chars"], x["date"]), reverse=True)

    top_hooks = [
        {"name": k, "count": v, "ratio": round(v / max(1, len(filtered)) * 100, 1)}
        for k, v in hook_counter.most_common(6)
    ]
    top_tags = [{"tag": k, "count": v} for k, v in tag_counter.most_common(16)]

    synthesis, ideas = _fallback_ideas(query, sector, top_hooks, top_tags, filtered)
    mode = "local_engine"
    llm_meta: Dict[str, Any] = {"provider": None, "model": None, "latency_ms": 0, "error": None}

    if use_llm and get_llm_status()["configured"] and filtered:
        ai_out, meta = _synthesize_ideas_with_llm(query, sector, len(filtered), top_hooks, top_tags, filtered)
        llm_meta = meta
        if ai_out and isinstance(ai_out.get("recommended_ideas"), list) and len(ai_out["recommended_ideas"]) >= 1:
            clean_ideas = []
            for item in ai_out["recommended_ideas"][:3]:
                if isinstance(item, dict) and item.get("headline"):
                    inspired = str(item.get("inspired_by") or "")
                    m_cid = re.search(r"CASE-\d+", inspired)
                    clean_ideas.append({
                        "angle": str(item.get("angle") or "深度选题"),
                        "headline": str(item.get("headline") or ""),
                        "format": str(item.get("format") or "策略复盘 / 内容拆解"),
                        "why": str(item.get("why") or ""),
                        "inspired_by": inspired,
                        "case_id": m_cid.group(0) if m_cid else (filtered[0]["id"] if filtered else ""),
                    })
            if clean_ideas:
                ideas = clean_ideas
                if ai_out.get("synthesis"):
                    synthesis = str(ai_out["synthesis"]).strip()
                mode = "llm_live"

    sample_cards = [
        {
            "id": s["id"],
            "date": s["date"],
            "sector": s["sector"],
            "title": s["title"],
            "abstract": s["abstract"] or (s["full_content"][:160] if s["full_content"] else ""),
            "tags": s["tags"][:MAX_CORE_TAGS],
            "hooks": s["hooks"],
            "ref_score": s["ref_score"],
            "quality_tier": s["quality_tier"],
            "chapters_count": s["chapters_count"],
            "content_chars": s["content_chars"],
            "has_rich_content": s["has_rich_content"],
            "has_transcript": s["has_transcript"],
        }
        for s in filtered[:limit]
    ]

    return {
        "source": source,
        "total_dataset": len(normalized),
        "rich_dataset": rich_dataset,
        "transcribed_dataset": transcribed_dataset,
        "total_chars": total_chars,
        "matched_count": len(filtered),
        "matched_rich_count": sum(1 for r in filtered if r["has_rich_content"]),
        "sectors": [{"name": k, "count": v} for k, v in sector_counter.most_common()],
        "top_hooks": top_hooks,
        "top_tags": top_tags,
        "samples": sample_cards,
        "synthesis": synthesis,
        "recommended_ideas": ideas,
        "mode": mode,
        "llm_meta": llm_meta,
    }
