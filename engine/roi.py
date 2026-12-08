"""PulseMKT — 活动/电商算账与防亏钱诊断 Agent 引擎（精确财务公式 + 商业案例库 RAG + 行业一键模板）

设计原则：
- 所有财务指标（单笔净赚、最多能花多少推广费、卖多少单回本、保本投产比、敏感性模拟）100% 由确定性 Python 精确算出
- 内置 4 套常见行业一键算账模板，零金融基础也能直接上手
- 启用 DeepSeek 时，同步从商业案例智库检索同行业定价/复购/提客单标杆案例（RAG），结合这盘账给出接地气的调优动作
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from engine.intel import retrieve_relevant_samples
from engine.llm_bridge import call_json_llm, get_llm_status

ROI_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "yoga_mat",
        "label": "运动百货 · 99元瑜伽垫",
        "product_context": "防滑护膝瑜伽垫（99元款）",
        "price": 99,
        "cogs": 28,
        "fulfillment": 10,
        "platform_rate": 6,
        "refund_rate": 5,
        "cac": 20,
        "fixed_cost": 3000,
        "ad_budget": 10000,
    },
    {
        "id": "coldbrew",
        "label": "快消饮品 · 39元冷萃组合装",
        "product_context": "早八冷萃咖啡 3 瓶组合装（39元）",
        "price": 39,
        "cogs": 12,
        "fulfillment": 6,
        "platform_rate": 5,
        "refund_rate": 2,
        "cac": 9,
        "fixed_cost": 2000,
        "ad_budget": 6000,
    },
    {
        "id": "skincare",
        "label": "美妆护肤 · 199元敏感肌防晒",
        "product_context": "敏感肌轻薄修护防晒霜（199元）",
        "price": 199,
        "cogs": 32,
        "fulfillment": 9,
        "platform_rate": 8,
        "refund_rate": 6,
        "cac": 65,
        "fixed_cost": 10000,
        "ad_budget": 30000,
    },
    {
        "id": "apparel_bag",
        "label": "服饰箱包 · 399元通勤托特包",
        "product_context": "自研真皮通勤托特包（399元）",
        "price": 399,
        "cogs": 115,
        "fulfillment": 15,
        "platform_rate": 6,
        "refund_rate": 15,
        "cac": 80,
        "fixed_cost": 5000,
        "ad_budget": 15000,
    },
]


def _generate_ai_growth_advice(
    product_context: str,
    verdict: str,
    inputs: Dict[str, float],
    metrics: Dict[str, Any],
    refs: List[Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    ref_lines = []
    for i, r in enumerate(refs[:3]):
        excerpt = (r.get("rag_excerpt") or r.get("abstract") or r["title"])[:260]
        ref_lines.append(f"{i+1}. [{r['id']} | {r.get('sector','品牌策略')}] 《{r['title']}》\n   核心思路：{excerpt}")
    ref_block = "\n".join(ref_lines) or "（无匹配案例）"

    sys_prompt = (
        "你是一位帮电商和消费品老板管钱、防亏本的实战经营顾问（说大白话，严禁堆砌英文缩写和假大空黑话）。\n"
        "以下财务数字已经由后端精确算出，请**严禁篡改任何数字**，而是结合这些精确数字、用户的产品以及下方从商业案例智库捞出的同行案例，"
        "直击要害地指出这盘生意最先该改哪里，并给出 3 条老板明天就能改的实在动作（如：怎么凑组合装抬客单、怎么压获客费、怎么把高退货率打下来）。\n"
        "严禁提及任何外部博主或短视频账号名称；引用下方案例时直接说案例编号和品牌打法即可。\n"
        "只输出合法 JSON 对象：\n"
        "{\n"
        '  "ai_summary": "80-130字大白话老板版结论：直接说这盘账能不能干、最卡脖子的是哪一项、先动哪个杠杆最划算",\n'
        '  "action_plan": [\n'
        '    {"lever": "大白话调优抓手（如：改卖组合装抬高客单价 / 换实测素材压低买客成本 / 详情页提前避坑降退货）", "action": "紧扣该产品、当前数字和参考案例的具体做法（60-100字大白话）", "expected_impact": "能多赚多少或省下多少（引用上方真实算出的数字）"}\n'
        "  ]\n"
        "}"
    )
    user_prompt = (
        f"卖的产品：{product_context or '通用消费品电商单品'}\n"
        f"盈亏体检结论：{verdict}\n"
        f"老板填的数字：卖价 ¥{inputs['price']}，进货/生产成本 ¥{inputs['cogs']}，快递包装 ¥{inputs['fulfillment']}，"
        f"平台抽佣 {inputs['platform_rate_pct']}%，退货损耗 {inputs['refund_rate_pct']}%，买 1 个成交客户的广告费 ¥{inputs['cac']}，"
        f"前期固定投入 ¥{inputs['fixed_cost']}，计划广告预算 ¥{inputs['ad_budget']}\n"
        f"精确算账结果：没算广告前每单毛利 ¥{metrics['gross_margin_before_ad']}，扣完广告每单净赚 ¥{metrics['unit_contribution']}（利润率 {metrics['contribution_margin_pct']}%），"
        f"买客广告费安全上限 ¥{metrics['max_affordable_cac']}，卖够 {metrics['breakeven_orders'] or '无法回本'} 单收回固定成本，"
        f"保本投产比 {metrics['breakeven_roas']}x，当前预估投产比 {metrics['est_roas']}x，这轮推广做完预计净赚 ¥{metrics['net_profit_est']}。\n"
        f"测算对比：如果把买客广告费压低 20%，预计净利变成 ¥{metrics['sim_cac_down_20_profit']}；如果做组合装把客单价抬高 15%，每单净赚变成 ¥{metrics['sim_aov_up_15_unit']}。\n\n"
        f"【从商业案例智库捞出的同行定价/复购/增长案例参考】\n{ref_block}\n\n"
        "请输出 JSON，action_plan 包含 3 条最实在、最先要做的调优动作。"
    )
    return call_json_llm(sys_prompt, user_prompt, timeout=50, max_tokens=1500, temperature=0.5)


def evaluate_roi(payload: Dict[str, Any], use_llm: bool = False) -> Dict[str, Any]:
    def num(key: str, default: float) -> float:
        try:
            return float(payload.get(key, default))
        except (TypeError, ValueError):
            return default

    product_context = (payload.get("product_context") or payload.get("product") or "").strip()

    price = max(1.0, num("price", 99.0))
    cogs = max(0.0, num("cogs", 28.0))
    fulfillment = max(0.0, num("fulfillment", 10.0))
    platform_rate_pct = max(0.0, min(50.0, num("platform_rate", 6.0)))
    refund_rate_pct = max(0.0, min(50.0, num("refund_rate", 5.0)))
    platform_rate = platform_rate_pct / 100.0
    refund_rate = refund_rate_pct / 100.0
    cac = max(0.0, num("cac", 20.0))
    fixed_cost = max(0.0, num("fixed_cost", 3000.0))
    ad_budget = max(0.0, num("ad_budget", 10000.0))

    platform_fee = round(price * platform_rate, 2)
    refund_loss = round(price * refund_rate, 2)
    var_cost_no_ad = round(cogs + fulfillment + platform_fee + refund_loss, 2)
    gross_margin_before_ad = round(price - var_cost_no_ad, 2)
    unit_contribution = round(gross_margin_before_ad - cac, 2)
    contribution_margin_pct = round((unit_contribution / price) * 100, 1)

    max_affordable_cac = round(max(0.0, gross_margin_before_ad * 0.60), 2)
    est_orders = int(ad_budget // cac) if cac > 0 else 0
    est_gmv = round(est_orders * price, 2)
    roas = round(est_gmv / ad_budget, 2) if ad_budget > 0 else 0.0
    breakeven_roas = round(price / gross_margin_before_ad, 2) if gross_margin_before_ad > 0 else 999.0

    breakeven_orders = math.ceil(fixed_cost / unit_contribution) if unit_contribution > 0 else None
    net_profit_est = round(est_orders * unit_contribution - fixed_cost, 2)

    sim_cac = round(cac * 0.8, 2)
    sim_cac_orders = int(ad_budget // sim_cac) if sim_cac > 0 else 0
    sim_cac_down_20_profit = round(sim_cac_orders * (gross_margin_before_ad - sim_cac) - fixed_cost, 2)
    sim_price = round(price * 1.15, 2)
    sim_aov_up_15_unit = round(sim_price - (cogs * 1.05 + fulfillment + sim_price * (platform_rate + refund_rate)) - cac, 2)

    diagnostics: List[str] = []
    if unit_contribution <= 0:
        verdict = "高危预警 · 卖一单亏一单，千万别投流"
        verdict_level = "danger"
        diagnostics.append(f"扣完所有成本和广告费后，每卖一单反而倒亏 ¥{abs(unit_contribution)}，广告费（¥{cac}）把毛利吃光了，严禁放大投放。")
    elif contribution_margin_pct < 20:
        verdict = "紧平衡 · 赚得太薄，经不起退货波动"
        verdict_level = "warn"
        diagnostics.append(f"每单只净赚 ¥{unit_contribution}（利润率 {contribution_margin_pct}%，健康线建议 ≥ 25%），退货多 3% 就可能白干。")
    else:
        verdict = "账面健康 · 可以先小步测试放量"
        verdict_level = "healthy"
        diagnostics.append(f"每卖一单净赚 ¥{unit_contribution}（利润率 {contribution_margin_pct}%），具备小步放量测试的基础。")

    if cac > max_affordable_cac and gross_margin_before_ad > 0:
        diagnostics.append(
            f"买 1 个客户的广告费（¥{cac}）已超出安全红线（¥{max_affordable_cac}，即没算广告前毛利的 60%），建议先靠免费自然流实测测出高点击素材再投钱。"
        )
    else:
        diagnostics.append(
            f"买客广告费控制在安全红线 ¥{max_affordable_cac} 以内；投产比(ROAS)做到 {breakeven_roas}x 以上才保本，按当前估算约 {roas}x。"
        )

    if refund_rate >= 0.08:
        diagnostics.append(f"退货损耗 {round(refund_rate * 100, 1)}% 偏高，每单白白丢掉 ¥{refund_loss}，建议详情页用大实拍讲清尺码/材质，把错买率打下来。")
    else:
        diagnostics.append(
            f"赚钱杠杆对比：如果把买客广告费压低 20% 到 ¥{sim_cac}，整轮净利能涨到 ¥{sim_cac_down_20_profit}；"
            f"如果配组合装把客单价抬到 ¥{sim_price}，每单净赚可涨到 ¥{sim_aov_up_15_unit}。"
        )

    breakdown = [
        {"label": "顾客实付售价", "value": price, "type": "income"},
        {"label": "拿货/生产成本", "value": -cogs, "type": "cost"},
        {"label": "快递运费与包装", "value": -fulfillment, "type": "cost"},
        {"label": "平台抽佣与支付费", "value": -platform_fee, "type": "cost"},
        {"label": "退货退款损耗", "value": -refund_loss, "type": "cost"},
        {"label": "买1个客户的推广费", "value": -cac, "type": "cost"},
        {"label": "每单实际净赚", "value": unit_contribution, "type": "result"},
    ]

    metrics: Dict[str, Any] = {
        "price": price,
        "gross_margin_before_ad": gross_margin_before_ad,
        "unit_contribution": unit_contribution,
        "contribution_margin_pct": contribution_margin_pct,
        "max_affordable_cac": max_affordable_cac,
        "breakeven_orders": breakeven_orders,
        "breakeven_roas": breakeven_roas,
        "est_orders": est_orders,
        "est_gmv": est_gmv,
        "est_roas": roas,
        "net_profit_est": net_profit_est,
        "sim_cac_down_20_profit": sim_cac_down_20_profit,
        "sim_aov_up_15_unit": sim_aov_up_15_unit,
    }

    # Retrieve relevant pricing/repurchase/margin cases from the brand case KB (RAG)
    rag_hint = f"{product_context} 定价 溢价 复购 利润 投流 退货 客单价"
    refs = retrieve_relevant_samples(rag_hint, limit=3)

    ai_summary = ""
    action_plan: List[Dict[str, str]] = []
    mode = "local_engine"
    mode_label = "精确算账（本地公式）"
    llm_meta: Dict[str, Any] = {"provider": None, "model": None, "latency_ms": 0, "error": None}

    if use_llm and get_llm_status()["configured"]:
        ai_out, llm_meta = _generate_ai_growth_advice(
            product_context,
            verdict,
            {
                "price": price,
                "cogs": cogs,
                "fulfillment": fulfillment,
                "platform_rate_pct": platform_rate_pct,
                "refund_rate_pct": refund_rate_pct,
                "cac": cac,
                "fixed_cost": fixed_cost,
                "ad_budget": ad_budget,
            },
            metrics,
            refs,
        )
        if ai_out and isinstance(ai_out.get("action_plan"), list):
            clean_plan = [
                {
                    "lever": str(p.get("lever") or "优化动作").strip(),
                    "action": str(p.get("action") or "").strip(),
                    "expected_impact": str(p.get("expected_impact") or "").strip(),
                }
                for p in ai_out["action_plan"][:3]
                if isinstance(p, dict) and str(p.get("action") or "").strip()
            ]
            if clean_plan:
                ai_summary = str(ai_out.get("ai_summary") or "").strip()
                action_plan = clean_plan
                mode = "llm_live"
                mode_label = f"精确算账 + DeepSeek 结合 {len(refs)} 篇同行案例诊断"

    return {
        "product_context": product_context,
        "verdict": verdict,
        "verdict_level": verdict_level,
        "metrics": metrics,
        "breakdown": breakdown,
        "diagnostics": diagnostics,
        "ai_summary": ai_summary,
        "action_plan": action_plan,
        "referenced_samples": refs,
        "mode": mode,
        "mode_label": mode_label,
        "llm_meta": llm_meta,
    }
