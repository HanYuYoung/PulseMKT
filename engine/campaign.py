"""PulseMKT — 活动策划 Agent 引擎（一句话智能拆解 + 可视化 RAG 翻案例 + 接地气落地全案）

核心流程（全程对用户可见）：
1. prepare_campaign_brief(): 接收用户的一句大白话需求（或结构化表单），智能拆解出产品/品类/人群/预算/卖点/目标，
   并立刻从商业案例智库做 RAG 检索，返回命中的 Top 5 标杆案例及各自核心干货，供前端实时展示。
2. generate_campaign_plan(): 结合拆解后的 Brief + 检索到的真实案例干货，调用 DeepSeek 输出说人话、可照着干的
   落地活动方案，并显式输出 `case_applications`（每一条参考案例具体怎么用到了当前方案里）。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from engine.intel import _make_rag_excerpt, get_case_detail, retrieve_relevant_samples
from engine.llm_bridge import call_json_llm, get_llm_status

# Grounded, plain-spoken one-sentence examples users can click immediately
QUICK_EXAMPLES: List[Dict[str, Any]] = [
    {
        "id": "keep_yoga",
        "label": "99元防滑瑜伽垫 · 5万小红书起量",
        "prompt": "我卖一款 99 元的防滑加厚瑜伽垫，主打出汗不打滑、10mm 护膝不硌膝盖、开垫没异味。预算 5 万元，主要想卖给在家跟练帕梅拉和做瑜伽的上班族女生，希望在小红书和抖音把销量做起来。",
        "brand": "防滑护膝瑜伽垫（99元款）",
        "category": "服饰与运动户外 / 居家健身装备",
        "audience": "22–35 岁居家跟练帕梅拉、瑜伽拉伸的上班族女性",
        "budget_wan": 5.0,
        "usp": "双面防滑出汗不移位 + 10mm 护膝不硌关节 + 开垫无异味",
        "goal": "打透不滑不硌膝盖口碑，靠小红书和抖音真实实测带动自然搜索出单",
        "tone": "实在真诚、不贩卖身材焦虑",
    },
    {
        "id": "coldbrew",
        "label": "写字楼12.9元冷萃咖啡 · 3万冷启动",
        "prompt": "我在上海写字楼附近做了一款 12.9 元的瓶装早八冷萃咖啡，0 糖不苦涩、开盖就能喝不用等排队。预算只有 3 万块，想在 14 天内先卖出 1000 瓶验证复购，顺便在小红书本地带点热度。",
        "brand": "巷口冷萃 · 12.9元早八冷萃",
        "category": "咖啡与茶饮 / 瓶装即饮咖啡",
        "audience": "上海陆家嘴/静安早八通勤白领、怕甜怕排队的人",
        "budget_wan": 3.0,
        "usp": "0糖低酸顺口 + 12.9元高性价比 + 3秒开盖即饮不排队",
        "goal": "14天卖出 1000 瓶跑通首单和复购，写字楼试饮加小红书本地种草",
        "tone": "早八打工人嘴替、清爽利落",
    },
    {
        "id": "skincare_sun",
        "label": "199元敏感肌防晒霜 · 15万冲大促",
        "prompt": "我们是国货护肤品牌，推一款 199 元的敏感肌专用轻薄防晒霜，不搓泥不假白、成膜快，带修护成分。预算 15 万，想在 618 前打爆口碑，拉高天猫和抖音旗舰店的搜索成交。",
        "brand": "敏感肌轻薄修护防晒霜（199元）",
        "category": "美妆与个护 / 功效防晒护肤",
        "audience": "20–35 岁敏感肌、换季泛红、每天通勤化妆的女性",
        "budget_wan": 15.0,
        "usp": "敏感肌不闷痘 + 30秒成膜不搓泥 + 后续跟妆服帖不假白",
        "goal": "大促前铺出真实口碑，拉高天猫和抖音店铺搜索转化与复购",
        "tone": "专业实测、坦诚讲成分和肤感",
    },
    {
        "id": "factory_brand",
        "label": "白牌代工厂转自有品牌 · 1万试水",
        "prompt": "我们以前是做箱包代工的白牌工厂，品质不输大牌但一直只能卖低价走量。现在想拿 1 万元预算试水做自己的轻奢通勤托特包品牌，卖 399 元，主打真皮耐磨能装下 14 寸电脑，怎么迈出第一步不亏钱？",
        "brand": "自研真皮通勤托特包（399元）",
        "category": "服饰与运动户外 / 通勤箱包白牌升级",
        "audience": "24–36 岁一线及新一线城市通勤女白领，想要大牌质感但不想交品牌税",
        "budget_wan": 1.0,
        "usp": "大牌同源工厂头层牛皮 + 轻量化能装14寸电脑 + 399元高质价比",
        "goal": "1万元极低预算跑通第一批 100 个种子客户和真实晒单，摆脱纯低价内卷",
        "tone": "实在源头好物、克制有质感",
    },
]

# Keep PRESETS keyed dictionary for full backward compatibility with tests & APIs
PRESETS: Dict[str, Dict[str, Any]] = {
    "fitness_gear": QUICK_EXAMPLES[0],
    "coldbrew_fmcg": QUICK_EXAMPLES[1],
    "sports_fmcg": {
        "label": "运动饮料 · 15万新品推广",
        "prompt": "我们推一款 0 糖低卡的电解质气泡饮，3 倍电解质补水快、冰镇喝很解渴。预算 15 万，面向一线城市夜跑、健身房和踢球白领，想做新品破圈和线下社群打卡。",
        "brand": "VOLT 90 电解质气泡饮",
        "category": "快消与新消费 / 运动功能饮料",
        "audience": "一线城市 20–32 岁夜跑、健身房和球类运动白领",
        "budget_wan": 15.0,
        "usp": "0糖低卡 + 3倍电解质速补 + 强气泡冰感解渴",
        "goal": "新品冷启动破圈 + 运动社群打卡拉新 + 小红书真实分享",
        "tone": "热血爽快、贴近真实运动人群",
    },
    "global_tech": {
        "label": "出海科技单品 · 20万海外首发",
        "prompt": "我们做了一款 62g 超轻的便携观影眼镜，插手机电脑就能看巨幕，面向欧美日差旅商务和掌机玩家。预算 20 万，想在 Amazon 和独立站首发打响口碑提升转化。",
        "brand": "LUMEN AIR 便携观影显示器",
        "category": "数码科技与跨境 / 跨境 DTC 硬件",
        "audience": "欧美及亚太 25–40 岁经常飞差旅的商务人士与掌机玩家",
        "budget_wan": 20.0,
        "usp": "62g 随身巨幕 + 即插即用 + 坐飞机不用低头伤颈椎",
        "goal": "Amazon 和独立站新品首发声量 + 海外博主真实测评拉转化",
        "tone": "直爽实用、科技松弛感",
    },
    "lifestyle_lean": QUICK_EXAMPLES[3],
}


def _extract_budget_from_text(text: str) -> Optional[float]:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(万|w|W)", text)
    if m:
        return max(0.5, float(m.group(1)))
    m2 = re.search(r"预算[约大概只有不到]*\s*(\d{4,6})\s*元?", text)
    if m2:
        return max(0.5, round(float(m2.group(1)) / 10000.0, 2))
    return None


def _parse_brief_heuristic(raw_prompt: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Instant zero-latency fallback parser if user enters one sentence and LLM is off."""
    text = (raw_prompt or "").strip()
    budget = payload.get("budget_wan")
    if budget in (None, "", 0):
        budget = _extract_budget_from_text(text) or 5.0
    try:
        budget_wan = max(0.5, float(budget))
    except (TypeError, ValueError):
        budget_wan = 5.0

    # Derive reasonable defaults from raw_prompt when individual fields are blank
    brand = (payload.get("brand") or "").strip()
    if not brand and text:
        # Grab first clause up to punctuation
        first_clause = re.split(r"[，,。！？!?\n]", text)[0].strip()
        brand = first_clause[:28] if first_clause else "当前推广产品"
    brand = brand or "新锐消费单品"

    category = (payload.get("category") or "").strip() or "消费品与新零售"
    audience = (payload.get("audience") or "").strip() or "有明确痛点的核心目标购买人群"
    usp = (payload.get("usp") or "").strip() or (text[:70] if text else "高质价比与真实使用体验优势")
    goal = (payload.get("goal") or "").strip() or (text if text else "用可控预算做出真实口碑和持续出单")
    tone = (payload.get("tone") or "").strip() or "说人话、实在接地气、有真实对比"

    return {
        "brand": brand,
        "category": category,
        "audience": audience,
        "budget_wan": budget_wan,
        "usp": usp,
        "goal": goal,
        "tone": tone,
        "raw_prompt": text,
    }


def _parse_brief_with_llm(raw_prompt: str, current: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Use DeepSeek to quickly turn one plain Chinese sentence into a clean structured Brief."""
    sys_prompt = (
        "你是接地气的实战营销搭档。用户用一句大白话描述了TA想推的产品和预算，"
        "请你帮TA自动拆解补全成结构化 Brief（如果用户没明说人群或调性，请按常识合理补全，不要写假大空黑话）。\n"
        "只输出合法 JSON 对象：\n"
        "{\n"
        '  "brand": "产品/品牌简称（如：99元防滑加厚瑜伽垫）",\n'
        '  "category": "所属行业与细分类目（如：运动装备 / 居家健身）",\n'
        '  "audience": "具体买单的人是谁（如：22-35岁在家跟练帕梅拉的上班族女生）",\n'
        '  "budget_wan": 5.0,\n'
        '  "usp": "2-3个消费者真正在意的具体卖点（用+分隔）",\n'
        '  "goal": "最实在的商业目标（如：小红书起量出单+验证复购）",\n'
        '  "tone": "说话风格（如：坦诚实测、不焦虑）",\n'
        '  "rag_keywords": "提取 6-10 个最适合去商业案例库检索同行打法的中文关键词，空格分隔"\n'
        "}"
    )
    user_prompt = f"用户原话：{raw_prompt}\n若用户已填写参考预算：{current.get('budget_wan')}万"
    data, _ = call_json_llm(sys_prompt, user_prompt, timeout=20, max_tokens=600, temperature=0.2)
    if not data or not data.get("brand"):
        return None
    try:
        bw = max(0.5, float(data.get("budget_wan") or current.get("budget_wan") or 5.0))
    except (TypeError, ValueError):
        bw = float(current.get("budget_wan") or 5.0)
    return {
        "brand": str(data.get("brand") or current["brand"]).strip(),
        "category": str(data.get("category") or current["category"]).strip(),
        "audience": str(data.get("audience") or current["audience"]).strip(),
        "budget_wan": bw,
        "usp": str(data.get("usp") or current["usp"]).strip(),
        "goal": str(data.get("goal") or current["goal"]).strip(),
        "tone": str(data.get("tone") or current["tone"]).strip(),
        "rag_keywords": str(data.get("rag_keywords") or "").strip(),
        "raw_prompt": raw_prompt,
    }


def _retrieve_campaign_refs(brief: Dict[str, Any], pinned_ref: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rag_query = " ".join([
        brief.get("brand", ""),
        brief.get("category", ""),
        brief.get("audience", ""),
        brief.get("usp", ""),
        brief.get("goal", ""),
        brief.get("rag_keywords", ""),
        brief.get("raw_prompt", ""),
    ])
    if pinned_ref:
        rag_query += f" {pinned_ref.get('headline', '')} {pinned_ref.get('title', '')} {pinned_ref.get('angle', '')}"
    refs = retrieve_relevant_samples(rag_query, limit=5)

    if pinned_ref and pinned_ref.get("case_id"):
        pinned_case = get_case_detail(str(pinned_ref["case_id"]))
        if pinned_case:
            pinned_entry = {
                "id": pinned_case["id"],
                "date": pinned_case["date"],
                "sector": pinned_case["sector"],
                "title": pinned_case["title"],
                "abstract": pinned_case["abstract"],
                "rag_excerpt": _make_rag_excerpt(pinned_case, max_chars=650),
                "chapters_count": pinned_case["chapters_count"],
                "content_chars": pinned_case["content_chars"],
                "has_rich_content": pinned_case["has_rich_content"],
                "has_transcript": pinned_case["has_transcript"],
                "ref_score": pinned_case["ref_score"],
                "quality_tier": pinned_case["quality_tier"],
                "tags": pinned_case["tags"][:5],
                "hooks": pinned_case["hooks"],
                "match_reason": "你指定重点借鉴的案例",
            }
            refs = [pinned_entry] + [r for r in refs if r.get("id") != pinned_entry["id"]]
            refs = refs[:5]
    return refs


def prepare_campaign_brief(payload: Dict[str, Any], use_llm: bool = True) -> Dict[str, Any]:
    """Step 1 + Step 2 of visible Agent workflow: parse user's plain request & retrieve RAG cases immediately."""
    raw_prompt = (payload.get("raw_prompt") or "").strip()
    pinned_ref = payload.get("pinned_reference") if isinstance(payload.get("pinned_reference"), dict) else None

    brief = _parse_brief_heuristic(raw_prompt, payload)
    parsed_by = "direct_fields"

    # If user gave a natural-language sentence, let DeepSeek unpack it cleanly,
    # then apply any explicitly filled optional fields as user overrides
    if raw_prompt and use_llm and get_llm_status()["configured"]:
        llm_brief = _parse_brief_with_llm(raw_prompt, brief)
        if llm_brief:
            brief = llm_brief
            parsed_by = "deepseek_parser"
    elif raw_prompt:
        parsed_by = "local_parser"

    for k in ("brand", "category", "audience", "usp", "goal", "tone"):
        v = (payload.get(k) or "").strip()
        if v:
            brief[k] = v
    if payload.get("budget_wan") not in (None, "", 0):
        try:
            brief["budget_wan"] = max(0.5, float(payload["budget_wan"]))
        except (TypeError, ValueError):
            pass

    refs = _retrieve_campaign_refs(brief, pinned_ref)
    return {
        "brief": brief,
        "parsed_by": parsed_by,
        "referenced_samples": refs,
        "pinned_reference": pinned_ref,
    }


def _normalize_budget_rows(rows: List[Dict[str, Any]], budget_wan: float) -> List[Dict[str, Any]]:
    cleaned: List[Dict[str, Any]] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        item = str(r.get("item") or "").strip()
        note = str(r.get("note") or "").strip()
        if not item:
            continue
        try:
            ratio = float(r.get("ratio_pct", 0))
        except (TypeError, ValueError):
            ratio = 0.0
        if ratio <= 0:
            ratio = 10.0
        cleaned.append({"item": item, "ratio_raw": ratio, "note": note or "按阶段效果动态调整"})

    if not cleaned:
        return []

    total_raw = sum(x["ratio_raw"] for x in cleaned)
    ratios = [max(1, int(round(x["ratio_raw"] / total_raw * 100))) for x in cleaned]
    diff = 100 - sum(ratios)
    if diff != 0:
        max_idx = max(range(len(ratios)), key=lambda i: ratios[i])
        ratios[max_idx] = max(1, ratios[max_idx] + diff)

    out: List[Dict[str, Any]] = []
    running_amt = 0.0
    for idx, (x, pct) in enumerate(zip(cleaned, ratios)):
        if idx == len(cleaned) - 1:
            amt = round(max(0.0, budget_wan - running_amt), 2)
        else:
            amt = round(budget_wan * pct / 100.0, 2)
            running_amt += amt
        out.append({
            "item": x["item"],
            "ratio_pct": pct,
            "amount_wan": amt,
            "note": x["note"],
        })
    return out


def _build_markdown(plan: Dict[str, Any]) -> str:
    md_lines = [
        f"# {plan['brand']} · 落地营销执行方案（预算 ¥{plan['budget_wan']:.1f} 万）",
        f"- **行业类目**：{plan['category']} | **买单人群**：{plan['audience']}",
        f"- **核心目标**：{plan['goal']} | **核心卖点**：{plan.get('usp', '')}",
        f"\n## 一、核心一句话打法\n**{plan['big_idea']}**\n\n{plan['insight']}",
        "\n### 3 条直接能用的宣传口号",
        *[f"- **{s['style']}**：{s['copy']}" for s in plan["slogans"]],
    ]
    apps = plan.get("case_applications") or []
    if apps:
        md_lines.append("\n## 二、本次借鉴了哪些同行案例（RAG 落地对照）")
        for a in apps:
            md_lines.append(f"- **参考 [{a.get('case_id','')}]《{a.get('case_title','')}》**：{a.get('borrowed','')} → **用在你这单**：{a.get('applied_to_you','')}")
    md_lines.extend([
        "\n## 三、怎么把货卖出去（3 个核心打法）",
        *[f"- **{m['touchpoint']}**：{m['action']}（验收标准：{m['kpi']}）" for m in plan["o2o_mechanics"]],
        "\n## 四、分阶段执行排期（照着干）",
        *[
            f"### {t['phase']}（{t['focus']}）\n" + "\n".join(f"- {a}" for a in t["actions"])
            for t in plan["timeline"]
        ],
        "\n## 五、钱怎么花最不亏（预算明细）",
        "| 花钱去向 | 占比 | 金额（万元） | 具体怎么花（单价/量级/预期） |",
        "|---|---:|---:|---|",
        *[f"| {b['item']} | {b['ratio_pct']}% | ¥{b['amount_wan']}万 | {b['note']} |" for b in plan["budget_rows"]],
        "\n## 六、防亏钱止损红线",
        *[f"- {r}" for r in plan["risks"]],
    ])
    return "\n".join(md_lines)


def _generate_local_fallback(
    brand: str,
    category: str,
    audience: str,
    goal: str,
    tone: str,
    usp: str,
    budget_wan: float,
    refs: List[Dict[str, Any]],
) -> Dict[str, Any]:
    is_lean = budget_wan <= 3.0
    is_global = any(k in (category + goal + brand).lower() for k in ["出海", "海外", "跨境", "amazon", "tiktok", "global", "dtc"])

    if is_lean:
        tier_label = "小预算试水打法（≤3万）"
        alloc = [
            {"item": "找精准素人/小微博主寄样拍实测", "ratio_pct": 38, "note": f"用有限预算换 20–35 篇真实对比笔记，重点拍清楚「{usp}」"},
            {"item": "自己拍 3–5 条高对比实测素材", "ratio_pct": 18, "note": "手机原相机实拍前后对比，别花冤枉钱找外包拍大片"},
            {"item": "小额投流测试（只推跑出来的好笔记）", "ratio_pct": 24, "note": "每条好笔记先投 300–500 元看点击和进店，不亏再加码"},
            {"item": "老客复购券与晒单返现", "ratio_pct": 12, "note": "包裹塞好评/复购小卡片，先把第一批种子客户留住"},
            {"item": "备用止损机动金", "ratio_pct": 8, "note": "留作爆款素材加投或突发补货周转"},
        ]
    elif is_global:
        tier_label = "跨境首发打法"
        alloc = [
            {"item": "海外场景实拍图与 Listing 详情页升级", "ratio_pct": 22, "note": f"首屏3秒看懂「{usp}」，减少老外理解成本"},
            {"item": "YouTube / TikTok / IG 垂类博主实测", "ratio_pct": 38, "note": "中腰部实测博主为主，评论区挂专属折扣码追踪出单"},
            {"item": "Amazon / Meta 精准再营销广告", "ratio_pct": 22, "note": "只追看过详情页或加购没买的高意向访客"},
            {"item": "真实买家 Review 激励与社媒互动", "ratio_pct": 10, "note": "快速攒够前 30 条带图好评破冰"},
            {"item": "测试止损储备金", "ratio_pct": 8, "note": "随时切掉低转化广告组"},
        ]
    else:
        tier_label = "中预算起量打法"
        alloc = [
            {"item": "小红书/抖音 1–5 万粉垂类 KOC 批量实测", "ratio_pct": 35, "note": f"集中火力把「{usp}」打成搜索词第一印象，每篇控制在几百元内"},
            {"item": "2–3 位垂类专业达人背书破圈", "ratio_pct": 22, "note": "用专业达人背书帮消费者打消“是不是智商税”的顾虑"},
            {"item": "高转化笔记信息流加热 + 搜索卡位", "ratio_pct": 23, "note": "只给自然互动前 20% 的好内容花钱加热，顺手接住搜索进店流量"},
            {"item": "老客复购与社群/体验试用活动", "ratio_pct": 12, "note": "联合目标人群常去的本地社群或老客拼团，拉高复购"},
            {"item": "备用与止损机动金", "ratio_pct": 8, "note": "严防单一渠道翻车"},
        ]

    budget_rows = _normalize_budget_rows(alloc, budget_wan)
    case_apps = [
        {
            "case_id": r["id"],
            "case_title": r["title"],
            "borrowed": (r.get("abstract") or r["title"])[:65],
            "applied_to_you": f"落到你的 {brand} 上：先把 ¥{budget_wan:.1f} 万预算聚焦在最容易出单的核心卖点「{usp[:24]}」，不分散铺量。",
        }
        for r in refs[:3]
    ]
    return {
        "insight": f"买「{category}」的人最怕花冤枉钱踩雷。面对「{audience}」，与其讲一堆漂亮口号，不如直接用真实前后对比把「{usp}」拍明白，让人一眼觉得“买它不会错”。",
        "big_idea": f"不吹参数直接实测：让 {audience[:16]} 一眼看懂「{brand}」为什么不踩雷",
        "slogans": [
            {"style": "痛点大白话", "copy": f"别再凑合将就了，用一次 {brand} 就知道省心在哪。"},
            {"style": "场景对比句", "copy": f"不吹花哨概念，实测「{usp[:22]}」直接见真章。"},
            {"style": "行动促单句", "copy": f"今天换掉踩雷旧款，给自己的日常一次真升级。"},
        ],
        "case_applications": case_apps,
        "budget_rows": budget_rows,
        "o2o_mechanics": [
            {
                "touchpoint": "第一步 · 真实痛点实测种草（拉进店）",
                "action": f"围绕「{usp}」拍最直白的前后对比内容，精准覆盖「{audience}」买前一定会搜的关键词。",
                "kpi": "笔记互动率 ≥ 4%，搜索进店转化 ≥ 3%",
            },
            {
                "touchpoint": "第二步 · 详情页对齐 + 评论区答疑（促下单）",
                "action": "把博主内容里最打动人的对比图直接放进店铺首屏，评论区提前回答大家最担心的 3 个顾虑，减少跳失。",
                "kpi": "进店加购率提升 15% 以上",
            },
            {
                "touchpoint": "第三步 · 老客晒单与复购留存（赚复利）",
                "action": "随包裹放一张简单直接的复购/晒单福利卡，让第一批满意客户帮你带新客，降低后面买流量的成本。",
                "kpi": "30 天复购或推荐占比 ≥ 15%",
            },
        ],
        "timeline": [
            {
                "phase": "第 1 周 · 小步测内容和卖点",
                "focus": "先花小钱测出最吸睛的痛点切口",
                "actions": [
                    f"上线首批围绕「{usp}」的真实实测内容，看自然流量哪条评论问链接最多。",
                    "把店铺首图、评价区置顶晒单和客服话术全部对齐。",
                ],
            },
            {
                "phase": "第 2–3 周 · 跑出好内容就放大",
                "focus": "把预算集中砸向已经验证能出单的素材",
                "actions": [
                    "筛出互动最好的前 20% 笔记加投加热，同步铺开中腰部实测博主。",
                    "每天盯单客成交成本，不赚钱的素材立刻停投换新。",
                ],
            },
            {
                "phase": "第 4 周 · 复盘留资产",
                "focus": "留下爆款脚本和老客复购池",
                "actions": [
                    "把出单最多的痛点话术沉淀成标准详情页和直播间话术。",
                    "给第一批已购客户推组合装或复购券，回笼现金流。",
                ],
            },
        ],
        "risks": [
            "【投流白烧钱止损】单个素材连投 2 轮（每次 300–500 元）如果进店成本超标或不出单，立刻停掉换标题封面，绝不硬扛。",
            "【种草和店铺脱节】达人讲的卖点和店铺首图必须 100% 统一，不然用户搜进来找不到重点直接划走。",
            "【预算兜底红线】永远留 8%–10% 备用金，别第一周就把钱全签死在不可退的坑位里。",
        ],
        "agent_trace": [
            f"1. 需求拆解：锁定产品「{brand}」、人群「{audience}」、预算 ¥{budget_wan:.1f} 万（{tier_label}）。",
            f"2. RAG 案例检索：从商业案例智库捞出 {len(refs)} 篇高相关行业标杆案例。",
            "3. 本地兜底模式：当前未调用大模型，已按接地气小步快跑框架输出可执行版本。",
        ],
    }


def _generate_with_llm(
    brand: str,
    category: str,
    audience: str,
    goal: str,
    tone: str,
    usp: str,
    budget_wan: float,
    refs: List[Dict[str, Any]],
    pinned_ref: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    ref_lines = []
    for i, r in enumerate(refs):
        excerpt = r.get("rag_excerpt") or r.get("abstract") or r["title"]
        ref_lines.append(
            f"{i+1}. [{r['id']} | {r.get('sector','品牌策略')} | {r.get('quality_tier','精选案例')}] 《{r['title']}》\n"
            f"   核心拆解要点：{excerpt}"
        )
    ref_block = "\n\n".join(ref_lines) or "（无匹配案例）"

    pinned_block = ""
    if pinned_ref:
        p_lines = []
        if pinned_ref.get("angle"):
            p_lines.append(f"- 指定策略切入角度：{pinned_ref['angle']}")
        if pinned_ref.get("headline"):
            p_lines.append(f"- 指定核心命题方向：{pinned_ref['headline']}")
        if pinned_ref.get("why"):
            p_lines.append(f"- 策略底层逻辑：{pinned_ref['why']}")
        if pinned_ref.get("case_id") or pinned_ref.get("inspired_by"):
            p_lines.append(f"- 指定重点对标案例：{pinned_ref.get('case_id', '')} {pinned_ref.get('inspired_by', '')}".strip())
        if p_lines:
            pinned_block = "\n【用户从案例智库显式指定的策划主轴（必须围绕此方向展开）】\n" + "\n".join(p_lines) + "\n"

    sys_prompt = (
        "你是一位极其接地气、帮无数中小消费品和电商老板真刀真枪卖过货的实战营销操盘手。\n"
        "请严格基于用户的真实产品、预算和下方从内部商业案例库检索出的标杆案例，给出一份**说人话、明天就能照着干**的落地营销方案。\n\n"
        "【接地气铁律（必须严格遵守）】\n"
        "1. **严禁假大空黑话！** 禁止出现“赋能、抓手、生态闭环、品效合一、占领心智、全链路沉淀、重构消费链路”等空洞 MBA/4A 词汇。要像面对面给老板出主意一样讲大白话、给具体操作。\n"
        "2. **动作必须具体到数量、渠道、单价和镜头！** 比如写清找多少个几万粉的什么博主、一篇大概给多少钱、具体拍哪 2 个镜头、评论区置顶写什么、一天花多少投流钱。\n"
        "3. **严守预算常识与算数严丝合缝**：预算 ≤ 3 万绝不建议搞线下大装置/大屏/头部达人；**最关键：budget_rows 每一行的 note 明细金额加起来必须严格等于「总预算 × 该行占比」**（例如总预算 15 万、占比 40% 就是 6 万，你的明细拆解加总必须是约 6 万，绝不能占比写 6 万但明细里算出来共 2.58 万！）。\n"
        "4. **必须让用户清楚看到你参考了下面哪几篇案例**！在 `case_applications` 里明确写出“借鉴了 [CASE-XXX] 的哪一招 → 具体变成你这次方案里的什么动作”，引用案例时直接标注案例编号和品牌打法即可。\n\n"
        "只输出一个合法 JSON 对象，字段严格如下：\n"
        "{\n"
        '  "insight": "90-140字大白话点破消费者为什么买/为什么犹豫，一针见血",\n'
        '  "big_idea": "一句好记、接地气、消费者一看就懂的核心卖点主张（15-30字）",\n'
        '  "slogans": [\n'
        '    {"style": "痛点大白话", "copy": "直接戳中日常烦心事的口语化句子"},\n'
        '    {"style": "场景反差句", "copy": "画面感强的对比句子"},\n'
        '    {"style": "促单行动句", "copy": "让人想马上试一下的句子"}\n'
        "  ],\n"
        '  "case_applications": [\n'
        '    {"case_id": "CASE-XXX", "case_title": "案例标题", "borrowed": "人家跑通的到底是什么招（30字以内大白话）", "applied_to_you": "具体抄到你这次方案里怎么干（45字以内具体动作）"}\n'
        "  ],\n"
        '  "o2o_mechanics": [\n'
        '    {"touchpoint": "第一步 · 具体做什么（如：小红书30位居家博主暴汗实测）", "action": "写清具体怎么拍、怎么挂链接/引搜索、怎么转化（70-120字大白话）", "kpi": "实在的验收数字"},\n'
        '    {"touchpoint": "第二步 · 具体做什么", "action": "具体执行动作", "kpi": "实在的验收数字"},\n'
        '    {"touchpoint": "第三步 · 具体做什么", "action": "具体执行动作", "kpi": "实在的验收数字"}\n'
        "  ],\n"
        '  "timeline": [\n'
        '    {"phase": "第1阶段 · 具体做什么（天数）", "focus": "这阶段唯一重点", "actions": ["照着干的动作1", "照着干的动作2"]},\n'
        '    {"phase": "第2阶段 · 具体做什么（天数）", "focus": "这阶段唯一重点", "actions": ["照着干的动作1", "照着干的动作2"]},\n'
        '    {"phase": "第3阶段 · 具体做什么（天数）", "focus": "这阶段唯一重点", "actions": ["照着干的动作1", "照着干的动作2"]}\n'
        "  ],\n"
        '  "budget_rows": [\n'
        '    {"item": "花钱去向（大白话）", "ratio_pct": 35, "note": "写清楚单价、数量和怎么花（如：30位1-3万粉博主×400元/篇=1.2万）"}\n'
        "  ],\n"
        '  "risks": ["【具体容易踩的坑】什么时候立刻叫停止损、怎么补救（纯中文字符串数组，共3条，不要输出对象/字典）"],\n'
        '  "agent_trace": [\n'
        '    "1. 需求判断：...",\n'
        '    "2. 案例借鉴逻辑：...",\n'
        '    "3. 预算花法逻辑：...",\n'
        '    "4. 止损校验：..."\n'
        "  ]\n"
        "}\n"
        "注意：case_applications 填 2–3 条最核心借鉴；budget_rows 填 4–5 项且 ratio_pct 总和为 100；slogans、o2o_mechanics、timeline、risks 各 3 项。"
    )

    user_prompt = (
        f"【老板/运营的真实需求】\n"
        f"- 产品：{brand}\n"
        f"- 类目：{category}\n"
        f"- 买单的人：{audience}\n"
        f"- 核心卖点：{usp}\n"
        f"- 想达成什么目标：{goal}\n"
        f"- 说话风格：{tone}\n"
        f"- 总预算：¥{budget_wan:.1f} 万元\n"
        f"{pinned_block}\n"
        f"【系统刚从商业案例智库为你翻出来的 5 篇对口品牌案例】\n"
        f"{ref_block}\n\n"
        "请直接输出严格符合 JSON 格式的接地气落地全案。"
    )

    data, meta = call_json_llm(sys_prompt, user_prompt, timeout=60, max_tokens=3000, temperature=0.65)
    if not data:
        return None, meta

    slogans = [
        {"style": str(s.get("style") or "备选"), "copy": str(s.get("copy") or "").strip()}
        for s in (data.get("slogans") or [])
        if isinstance(s, dict) and str(s.get("copy") or "").strip()
    ]
    case_apps = [
        {
            "case_id": str(a.get("case_id") or "").strip(),
            "case_title": str(a.get("case_title") or "").strip(),
            "borrowed": str(a.get("borrowed") or "").strip(),
            "applied_to_you": str(a.get("applied_to_you") or "").strip(),
        }
        for a in (data.get("case_applications") or [])
        if isinstance(a, dict) and (a.get("borrowed") or a.get("applied_to_you"))
    ]
    mechs = [
        {
            "touchpoint": str(m.get("touchpoint") or "").strip(),
            "action": str(m.get("action") or "").strip(),
            "kpi": str(m.get("kpi") or "过程指标追踪").strip(),
        }
        for m in (data.get("o2o_mechanics") or [])
        if isinstance(m, dict) and str(m.get("touchpoint") or "").strip() and str(m.get("action") or "").strip()
    ]
    timeline = [
        {
            "phase": str(t.get("phase") or "").strip(),
            "focus": str(t.get("focus") or "").strip(),
            "actions": [str(a).strip() for a in (t.get("actions") or []) if str(a).strip()],
        }
        for t in (data.get("timeline") or [])
        if isinstance(t, dict) and str(t.get("phase") or "").strip() and t.get("actions")
    ]
    budget_rows = _normalize_budget_rows(data.get("budget_rows") or [], budget_wan)
    risks: List[str] = []
    for r in data.get("risks") or []:
        if isinstance(r, dict):
            rk = str(r.get("risk") or r.get("title") or r.get("issue") or "").strip()
            act = str(r.get("action") or r.get("solution") or r.get("fix") or r.get("detail") or "").strip()
            if rk and act:
                risks.append(f"【{rk}】{act}")
            elif rk or act:
                risks.append(rk or act)
        else:
            s = str(r).strip()
            if s:
                risks.append(s)
    trace = [str(t).strip() for t in (data.get("agent_trace") or []) if str(t).strip()]
    big_idea = str(data.get("big_idea") or "").strip()
    insight = str(data.get("insight") or "").strip()

    if not (big_idea and insight and len(slogans) >= 2 and len(mechs) >= 2 and len(timeline) >= 2 and budget_rows):
        meta = dict(meta)
        meta["error"] = "模型返回字段不完整，已安全回退至本地规则引擎"
        return None, meta

    return {
        "insight": insight,
        "big_idea": big_idea,
        "slogans": slogans[:4],
        "case_applications": case_apps[:4],
        "o2o_mechanics": mechs[:4],
        "timeline": timeline[:4],
        "budget_rows": budget_rows,
        "risks": risks[:5] or ["【防亏钱止损】单条内容连测 2 轮不赚钱立刻停投换素材。"],
        "agent_trace": trace[:6],
    }, meta


def generate_campaign_plan(payload: Dict[str, Any], use_llm: bool = False) -> Dict[str, Any]:
    # Support pre-prepared brief & refs from /api/campaign/prepare (avoids duplicate work!)
    pre_brief = payload.get("prepared_brief") if isinstance(payload.get("prepared_brief"), dict) else None
    pinned_ref = payload.get("pinned_reference") if isinstance(payload.get("pinned_reference"), dict) else None

    if pre_brief:
        brief = pre_brief
    else:
        raw_prompt = (payload.get("raw_prompt") or "").strip()
        brief = _parse_brief_heuristic(raw_prompt, payload)
        if raw_prompt and not payload.get("manual_override") and use_llm and get_llm_status()["configured"]:
            parsed = _parse_brief_with_llm(raw_prompt, brief)
            if parsed:
                brief = parsed

    brand = brief["brand"]
    category = brief["category"]
    audience = brief["audience"]
    goal = brief["goal"]
    tone = brief["tone"]
    usp = brief["usp"]
    budget_wan = max(0.5, float(brief["budget_wan"]))

    pre_refs = payload.get("prepared_refs")
    refs = pre_refs if isinstance(pre_refs, list) and pre_refs else _retrieve_campaign_refs(brief, pinned_ref)

    llm_meta: Dict[str, Any] = {"provider": None, "model": None, "latency_ms": 0, "error": None}
    mode = "local_engine"
    mode_label = "本地规则引擎"
    core: Optional[Dict[str, Any]] = None

    if use_llm and get_llm_status()["configured"]:
        core, llm_meta = _generate_with_llm(brand, category, audience, goal, tone, usp, budget_wan, refs, pinned_ref=pinned_ref)
        if core is not None:
            mode = "llm_live"
            rich_refs = sum(1 for r in refs if r.get("has_rich_content"))
            mode_label = f"{llm_meta.get('provider') or 'DeepSeek'} 实时操盘 · 已融合 {len(refs)} 篇对口案例（{rich_refs} 篇含完整拆解）"

    if core is None:
        core = _generate_local_fallback(brand, category, audience, goal, tone, usp, budget_wan, refs)
        if use_llm and llm_meta.get("error"):
            mode_label = f"本地规则回退（{llm_meta['error']}）"

    result: Dict[str, Any] = {
        "brand": brand,
        "category": category,
        "audience": audience,
        "goal": goal,
        "tone": tone,
        "usp": usp,
        "budget_wan": budget_wan,
        "mode": mode,
        "mode_label": mode_label,
        "llm_meta": llm_meta,
        "referenced_samples": refs,
        **core,
    }
    result["markdown"] = _build_markdown(result)
    return result
