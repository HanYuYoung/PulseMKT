"""PulseMKT — 全域种草 & 出海双语内容工厂 Agent 引擎（一句话生成 + 可视化 RAG 翻案例 + 接地气真人感文案）

流程：
1. prepare_content_brief(): 把用户的一句大白话拆成产品/卖点/场景/风格，并立刻从商业案例智库检索相关品牌案例与钩子；
2. generate_content_pack(): 结合案例参考，用说人话的真人种草口吻一次输出卖点翻译表、小红书 A/B/C 标题+正文+置顶评论、
   抖音 20s 分镜，以及 Amazon / TikTok / Instagram 地道英文文案。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from engine.intel import retrieve_relevant_samples
from engine.llm_bridge import call_json_llm, get_llm_status

CONTENT_EXAMPLES: List[Dict[str, str]] = [
    {
        "label": "99元防滑瑜伽垫",
        "prompt": "帮我写一款 99 元防滑加厚瑜伽垫的推广文案，卖点是双面防滑出汗不移位、10mm 护膝不硌膝盖、开垫没异味，主要给在家跟练帕梅拉和拉伸的女生看，口气真诚别像硬广。",
        "product": "Keep 居家防滑加厚瑜伽垫（99元）",
        "features": "双面防滑抓地纹理, 10mm 护膝高回弹, 环保 TPE 无异味, 附便携收纳捆绑带",
        "scenario": "居家帕梅拉跟练, 晨间拉伸放松, 新手地板核心训练",
        "tone": "真实踩坑分享口吻、接地气不吹牛",
    },
    {
        "label": "12.9元早八冷萃咖啡",
        "prompt": "帮我写 12.9 元瓶装早八冷萃咖啡的种草笔记和短视频脚本，卖点是 0 糖不苦涩、12 小时慢萃低酸、开盖 3 秒直接喝不用排队，给每天赶地铁的写字楼打工人看。",
        "product": "巷口冷萃 · 12.9元早八冷萃咖啡",
        "features": "0糖无负担, 12小时慢萃低酸不涩, 3秒开盖即饮不排队, 12.9元高性价比",
        "scenario": "早八挤地铁通勤, 写字楼工位续命, 下午犯困提神",
        "tone": "打工人早八嘴替、爽快接地气",
    },
    {
        "label": "199元敏感肌防晒霜",
        "prompt": "帮我写一款 199 元敏感肌专用轻薄防晒霜的文案，主打不搓泥不假白、30 秒成膜、温和不闷痘，给每天通勤要化妆的敏感肌女生看。",
        "product": "敏感肌轻薄修护防晒霜（199元）",
        "features": "30秒快成膜不粘腻, 后续跟妆不搓泥不假白, 温和修护不闷痘, SPF50+高倍防护",
        "scenario": "早起赶时间通勤底妆, 夏天户外暴晒补涂, 换季敏感期防护",
        "tone": "成分党实测大实话、真诚避坑",
    },
]


def _parse_list(raw: str, fallback: str) -> List[str]:
    text = (raw or "").strip() or fallback
    items = [x.strip() for x in text.replace("，", ",").replace("、", ",").replace("\n", ",").split(",") if x.strip()]
    return items or [text]


def _parse_content_prompt_heuristic(raw_prompt: str, payload: Dict[str, Any]) -> Dict[str, str]:
    text = (raw_prompt or "").strip()
    product = (payload.get("product") or "").strip()
    if not product and text:
        product = re.split(r"[，,。！？!?\n]", text)[0].replace("帮我写", "").replace("一款", "").strip()[:28]
    product = product or "防滑加厚瑜伽垫"
    features = (payload.get("features") or "").strip() or (text[:90] if text else "双面防滑, 10mm 护膝高回弹, 无异味")
    scenario = (payload.get("scenario") or "").strip() or "日常高频使用痛点场景"
    tone = (payload.get("tone") or "").strip() or "说人话、真实测评对比、像朋友安利"
    return {"product": product, "features": features, "scenario": scenario, "tone": tone, "raw_prompt": text}


def _parse_content_prompt_with_llm(raw_prompt: str, current: Dict[str, str]) -> Optional[Dict[str, str]]:
    sys_prompt = (
        "把用户一句大白话拆成写文案所需的 4 个要素，只输出合法 JSON：\n"
        '{"product":"产品名","features":"用逗号分隔的3-4个具体卖点","scenario":"用逗号分隔的2-3个具体使用场景","tone":"接地气的表达口吻"}'
    )
    data, _ = call_json_llm(sys_prompt, f"用户原话：{raw_prompt}", timeout=18, max_tokens=450, temperature=0.2)
    if not data or not data.get("product"):
        return None
    return {
        "product": str(data.get("product") or current["product"]).strip(),
        "features": str(data.get("features") or current["features"]).strip(),
        "scenario": str(data.get("scenario") or current["scenario"]).strip(),
        "tone": str(data.get("tone") or current["tone"]).strip(),
        "raw_prompt": raw_prompt,
    }


def prepare_content_brief(payload: Dict[str, Any], use_llm: bool = True) -> Dict[str, Any]:
    raw_prompt = (payload.get("raw_prompt") or "").strip()
    brief = _parse_content_prompt_heuristic(raw_prompt, payload)
    parsed_by = "direct_fields"
    if raw_prompt and use_llm and get_llm_status()["configured"]:
        llm_brief = _parse_content_prompt_with_llm(raw_prompt, brief)
        if llm_brief:
            brief = llm_brief
            parsed_by = "deepseek_parser"
    elif raw_prompt:
        parsed_by = "local_parser"

    for k in ("product", "features", "scenario", "tone"):
        v = (payload.get(k) or "").strip()
        if v:
            brief[k] = v

    refs = retrieve_relevant_samples(f"{brief['product']} {brief['features']} {brief['scenario']} {raw_prompt}", limit=4)
    return {"brief": brief, "parsed_by": parsed_by, "referenced_samples": refs}


def _generate_local_fallback(
    product: str,
    feature_list: List[str],
    scenario_pool: List[str],
    scenario_raw: str,
    tone: str,
) -> Dict[str, Any]:
    pain_templates = [
        "在「{sc}」的时候，买错产品最烦人；「{feat}」直接把这个最劝退的小毛病解决掉。",
        "「{sc}」天天都要用，顺不顺手决定会不会吃灰；「{feat}」上手一次就能明显感觉到舒服。",
        "「{sc}」最怕宣传说得天花乱坠买回来翻车；「{feat}」把真实痛点做扎实了。",
        "在「{sc}」里，省心比花哨重要得多；「{feat}」让你用着踏实不用操心。",
    ]
    emotion_templates = [
        "不用再凑合将就，买回来真能天天用上",
        "少踩一次雷，把钱花在真正舒服的细节上",
        "用顺手了，每天坚持变得一点也不费劲",
        "不交智商税，只为实打实的好体验买单",
    ]
    translations: List[Dict[str, str]] = []
    for idx, feat in enumerate(feature_list[:4]):
        sc = scenario_pool[idx % len(scenario_pool)]
        translations.append({
            "spec": feat,
            "scene_pain": pain_templates[idx % len(pain_templates)].format(sc=sc, feat=feat),
            "emotional_hook": emotion_templates[idx % len(emotion_templates)],
        })

    main_sc = scenario_pool[0]
    xhs_titles = [
        {"variant": "A · 痛点反差型", "title": f"踩过几次坑才懂！在「{main_sc}」里选 {product}，最该看这点"},
        {"variant": "B · 真实测评型", "title": f"实测一周说大实话｜{product} 在「{main_sc}」到底值不值？"},
        {"variant": "C · 朋友安利型", "title": f"终于不用再将就了：用 {product} 把「{main_sc}」变舒服太多"},
    ]
    tag_name = product.split()[0].replace("#", "")[:12]
    xhs_body = (
        f"之前在「{scenario_raw}」里踩过不少雷，买回来吃灰的比真用的还多。\n"
        f"最近认真实测了一阵【{product}】，说几句大实话，最戳我的不是宣传图，而是这几个细节：\n\n"
        + "\n".join(f"✅ {t['spec']}：{t['emotional_hook']}" for t in translations[:4])
        + f"\n\n💡 给观望姐妹/兄弟的实在建议：\n"
        f"如果你平时经常处在「{main_sc}」场景，挑的时候照着上面这几点去比，基本不会踩坑。\n\n"
        f"👇 评论区聊聊你之前踩过啥雷？需要对比避坑清单的直接扣「清单」。\n"
        f"#{tag_name} #真实测评 #好物分享 #避坑指南"
    )
    storyboard = [
        {"time": "0–3s（抓眼球痛点）", "visual": f"直接拍「{main_sc}」里最让人抓狂的踩雷特写，字幕放大痛点。", "copy": f"在「{main_sc}」里，你是不是也快被这个毛病逼疯了？"},
        {"time": "3–9s（现场反转对比）", "visual": f"一镜切到「{product}」实拍演示「{feature_list[0]}」的直观效果。", "copy": f"换了 {product} 之后，光看「{feature_list[0]}」这一项，差别太明显了。"},
        {"time": "9–16s（核心卖点实拍）", "visual": f"连续特写实测：{' / '.join(feature_list[:3])}，配简洁大字。", "copy": "别听一堆听不懂的参数，好不好用，上场实测最诚实。"},
        {"time": "16–20s（引导互动）", "visual": f"人物轻松完成「{main_sc}」+ 产品定格 + 引导评论贴片。", "copy": f"想知道怎么挑不踩雷的，评论区留言我把避坑要点发你。"},
    ]
    feat_en = ", ".join(feature_list[:3])
    en_bullets = [
        f"BUILT FOR REAL ROUTINES: Designed around {feature_list[0]} to solve everyday friction during {main_sc}.",
        f"DETAILS YOU ACTUALLY FEEL: Combines {feat_en} for dependable daily performance with zero gimmicks.",
        f"EASY TO STICK WITH: Made for consistent comfort and reliability so it actually gets used every day.",
    ]
    tiktok_hook = f"POV: You finally stopped settling and upgraded your {main_sc} routine with {product}. #HonestReview #DailyUpgrade #SmartFinds"
    ig_caption = (
        f"Better details change the whole routine.\n"
        f"Meet {product} — built around what actually matters when you use it every day.\n"
        f"Save this for your next upgrade. #EverydayEssentials #RealReview"
    )
    return {
        "rag_takeaway": "已结合行业案例库高共鸣表达结构：先演真实痛点，再给直观对比，避免空念参数。",
        "translations": translations,
        "xiaohongshu": {
            "ab_titles": xhs_titles,
            "body": xhs_body,
            "pinned_comment": f"把大家挑 {product} 最常问的避坑细节整理好了～需要的直接评论区扣「清单」！",
        },
        "douyin_storyboard": storyboard,
        "global_english": {
            "amazon_bullets": en_bullets,
            "tiktok_hook": tiktok_hook,
            "instagram_caption": ig_caption,
        },
    }


def _generate_with_llm(
    product: str,
    feature_list: List[str],
    scenario_raw: str,
    tone: str,
    refs: List[Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    ref_lines = []
    for i, r in enumerate(refs):
        excerpt = (r.get("rag_excerpt") or r.get("abstract") or r["title"])[:260]
        ref_lines.append(f"{i+1}. [{r['id']} | {r.get('sector','品牌策略')}] 《{r['title']}》\n   核心拆解：{excerpt}")
    ref_block = "\n".join(ref_lines) or "（无匹配案例）"

    sys_prompt = (
        "你是一位非常接地气、写过无数篇真能出单爆文的小红书/抖音/跨境内容操盘手。\n"
        "请紧扣用户的真实产品、卖点和场景，写出**像真人在发分享、完全没有 AI 官话味**的多平台可直接发布文案。\n\n"
        "【严格要求】\n"
        "1. 彻底禁用“赋能、品质升级、诠释、重塑、打造极致体验”等假大空 AI 广告腔！要像闺蜜/朋友聊天安利一样讲具体细节（比如出汗打滑、跪姿膝盖疼、早八赶地铁、涂防晒搓泥等）。\n"
        "2. 在 `rag_takeaway` 中用 1–2 句大白话说明本次文案具体吸收了下方哪篇行业案例的什么卖点/表达思路（严禁提及任何外部博主或账号名字）。\n"
        "3. 英文部分必须是老外母语口吻（Amazon 卖点用 ALL-CAPS 开头 + 场景收益，TikTok Hook 短平快口语化，IG 文案自然克制）。\n\n"
        "只输出合法 JSON 对象，字段严格如下：\n"
        "{\n"
        '  "rag_takeaway": "50-90字，说明本次文案借鉴了下方哪篇案例（写 CASE-XXX）的什么切口或卖点逻辑",\n'
        '  "translations": [\n'
        '    {"spec": "原始卖点", "scene_pain": "具体场景里的烦心事怎么被它解决（40-70字大白话）", "emotional_hook": "一句好记顺口的金句（15-28字）"}\n'
        "  ],\n"
        '  "xiaohongshu": {\n'
        '    "ab_titles": [\n'
        '      {"variant": "A · 痛点反差型", "title": "22字以内真人感爆款标题"},\n'
        '      {"variant": "B · 实测干货型", "title": "22字以内真人感爆款标题"},\n'
        '      {"variant": "C · 情绪共鸣型", "title": "22字以内真人感爆款标题"}\n'
        "    ],\n"
        '    "body": "280-450字完整小红书正文（真人分享口吻、清晰分段、emoji、实在建议、评论互动钩子和4-6个精准标签）",\n'
        '    "pinned_comment": "针对该产品买家最关心疑问的置顶评论（带互动引流）"\n'
        "  },\n"
        '  "douyin_storyboard": [\n'
        '    {"time": "0–3s（抓眼球痛点）", "visual": "具体拍什么画面", "copy": "自然口播大白话"},\n'
        '    {"time": "3–9s（现场反转）", "visual": "具体拍什么画面", "copy": "自然口播大白话"},\n'
        '    {"time": "9–16s（卖点实拍）", "visual": "具体拍什么画面", "copy": "自然口播大白话"},\n'
        '    {"time": "16–20s（促单互动）", "visual": "具体拍什么画面", "copy": "自然口播大白话"}\n'
        "  ],\n"
        '  "global_english": {\n'
        '    "amazon_bullets": ["HEADLINE 1: ...", "HEADLINE 2: ...", "HEADLINE 3: ..."],\n'
        '    "tiktok_hook": "Native English TikTok opening hook + 3 relevant hashtags",\n'
        '    "instagram_caption": "Native English Instagram caption with subtle CTA and hashtags"\n'
        "  }\n"
        "}"
    )

    user_prompt = (
        f"【产品输入】\n"
        f"- 产品名称：{product}\n"
        f"- 核心卖点：{', '.join(feature_list)}\n"
        f"- 真实使用场景：{scenario_raw}\n"
        f"- 说话口吻：{tone}\n\n"
        f"【内部商业案例智库参考思路与表达钩子】\n{ref_block}\n\n"
        "请为全部卖点（最多4条）产出 translations，并输出完整、接地气、可直接发布的 JSON 全域双语内容包。"
    )

    data, meta = call_json_llm(sys_prompt, user_prompt, timeout=60, max_tokens=2800, temperature=0.75)
    if not data:
        return None, meta

    trans = [
        {
            "spec": str(t.get("spec") or "").strip(),
            "scene_pain": str(t.get("scene_pain") or "").strip(),
            "emotional_hook": str(t.get("emotional_hook") or "").strip(),
        }
        for t in (data.get("translations") or [])
        if isinstance(t, dict) and str(t.get("spec") or "").strip() and str(t.get("scene_pain") or "").strip()
    ]
    xhs = data.get("xiaohongshu") if isinstance(data.get("xiaohongshu"), dict) else {}
    ab_titles = [
        {"variant": str(a.get("variant") or "备选"), "title": str(a.get("title") or "").strip()}
        for a in (xhs.get("ab_titles") or [])
        if isinstance(a, dict) and str(a.get("title") or "").strip()
    ]
    body = str(xhs.get("body") or "").strip()
    pinned = str(xhs.get("pinned_comment") or "").strip()

    story = [
        {
            "time": str(s.get("time") or "").strip(),
            "visual": str(s.get("visual") or "").strip(),
            "copy": str(s.get("copy") or "").strip(),
        }
        for s in (data.get("douyin_storyboard") or [])
        if isinstance(s, dict) and str(s.get("visual") or "").strip()
    ]
    ge = data.get("global_english") if isinstance(data.get("global_english"), dict) else {}
    bullets = [str(b).strip() for b in (ge.get("amazon_bullets") or []) if str(b).strip()]
    tk_hook = str(ge.get("tiktok_hook") or "").strip()
    ig_cap = str(ge.get("instagram_caption") or "").strip()

    if not (trans and len(ab_titles) >= 2 and body and len(story) >= 3 and bullets):
        meta = dict(meta)
        meta["error"] = "模型返回内容包字段不完整，已安全回退至本地规则引擎"
        return None, meta

    return {
        "rag_takeaway": str(data.get("rag_takeaway") or "").strip(),
        "translations": trans[:5],
        "xiaohongshu": {
            "ab_titles": ab_titles[:3],
            "body": body,
            "pinned_comment": pinned or "评论区说说你的使用场景，帮你避坑选款！",
        },
        "douyin_storyboard": story[:4],
        "global_english": {
            "amazon_bullets": bullets[:4],
            "tiktok_hook": tk_hook or bullets[0],
            "instagram_caption": ig_cap or tk_hook,
        },
    }, meta


def generate_content_pack(payload: Dict[str, Any], use_llm: bool = False) -> Dict[str, Any]:
    pre_brief = payload.get("prepared_brief") if isinstance(payload.get("prepared_brief"), dict) else None
    if pre_brief:
        brief = pre_brief
    else:
        raw_prompt = (payload.get("raw_prompt") or "").strip()
        brief = _parse_content_prompt_heuristic(raw_prompt, payload)
        if raw_prompt and not payload.get("manual_override") and use_llm and get_llm_status()["configured"]:
            parsed = _parse_content_prompt_with_llm(raw_prompt, brief)
            if parsed:
                brief = parsed

    product = brief["product"]
    features_raw = brief["features"]
    scenario = brief["scenario"]
    tone = brief["tone"]

    feature_list = _parse_list(features_raw, features_raw)
    scenario_pool = _parse_list(scenario, scenario)

    pre_refs = payload.get("prepared_refs")
    refs = pre_refs if isinstance(pre_refs, list) and pre_refs else retrieve_relevant_samples(f"{product} {features_raw} {scenario}", limit=4)

    llm_meta: Dict[str, Any] = {"provider": None, "model": None, "latency_ms": 0, "error": None}
    mode = "local_engine"
    mode_label = "本地规则引擎"
    core: Optional[Dict[str, Any]] = None

    if use_llm and get_llm_status()["configured"]:
        core, llm_meta = _generate_with_llm(product, feature_list, scenario, tone, refs)
        if core is not None:
            mode = "llm_live"
            rich_refs = sum(1 for r in refs if r.get("has_rich_content"))
            mode_label = f"{llm_meta.get('provider') or 'DeepSeek'} 实时创作 · 融合 {len(refs)} 篇行业案例（{rich_refs} 篇含完整拆解）"

    if core is None:
        core = _generate_local_fallback(product, feature_list, scenario_pool, scenario, tone)
        if use_llm and llm_meta.get("error"):
            mode_label = f"本地规则回退（{llm_meta['error']}）"

    return {
        "product": product,
        "features": features_raw,
        "scenario": scenario,
        "tone": tone,
        "mode": mode,
        "mode_label": mode_label,
        "llm_meta": llm_meta,
        "referenced_samples": refs,
        **core,
    }
