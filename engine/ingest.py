"""PulseMKT — 商业策略案例智库结构化入库与标签索引引擎

将 `data/` 目录下的商业案例文档解析、结构化归档并按行业赛道编目，生成统一的案例知识库索引：
1. 标准化案例编号（`CASE-001` ...）、正文结构与 5 个核心策略标签
2. 自动归类到 7 大行业赛道（咖啡与茶饮、美妆与个护、服饰与运动户外、餐饮与本地生活、快消与新消费、数码科技与跨境、品牌定位与增长方法论）
3. 支持就地标签精简与安全增量刷新（原知识库防误清保护 + 自动备份）

支持命令行直接运行：
    python3 -m engine.ingest
    python3 -m engine.ingest --prune-tags
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SNAPSHOT_PATH = DATA_DIR / "brand_intel_snapshot.json"

# 7 大核心行业赛道分类词表
SECTOR_RULES: List[Tuple[str, List[str]]] = [
    ("咖啡与茶饮", ["咖啡", "瑞幸", "库迪", "星巴克", "喜茶", "霸王茶姬", "蜜雪", "茶饮", "奶茶", "椰子水", "三号椰", "三立方", "gaga", "grid", "costa", "柠檬茶", "茶百道", "古茗", "沪上阿姨", "手冲", "拿铁", "美式"]),
    ("美妆与个护", ["美妆", "护肤", "彩妆", "珀莱雅", "韩束", "修丽可", "半亩花田", "面霜", "精华", "口红", "防晒", "洗发", "护发", "美护", "抗衰", "香薰", "香水", "花西子", "橘朵", "毛戈平", "dpdp", "欧莱雅", "兰蔻"]),
    ("服饰与运动户外", ["服饰", "服装", "鞋", "运动", "户外", "健身", "瑜伽", "lululemon", "始祖鸟", "耐克", "nike", "阿迪", "优衣库", "蕉下", "凯乐石", "迪桑特", "拉夫劳伦", "美力城", "波司登", "安踏", "李宁", "山下有松", "包袋", "箱包", "轻奢", "古良吉吉", "裘真", "羽绒服", "冲锋衣"]),
    ("餐饮与本地生活", ["餐饮", "火锅", "海底捞", "老乡鸡", "西贝", "呷哺", "猪脚饭", "快餐", "酒店", "亚朵", "青旅", "民宿", "外卖", "门店", "加盟", "餐厅", "面馆", "烘焙", "烧烤", "小酒馆", "旅游", "文旅"]),
    ("快消与新消费", ["快消", "饮品", "农夫山泉", "东鹏", "元气森林", "乐事", "薯片", "方便面", "零食", "山姆", "胖东来", "泡泡玛特", "盲盒", "潮玩", "母婴", "宠物", "零售", "商超", "便利店", "食品", "牛奶", "一鸣", "雪糕", "啤酒", "白酒"]),
    ("数码科技与跨境", ["苹果", "apple", "小米", "华为", "特斯拉", "汽车", "新能源", "手机", "ai", "智能", "硬件", "数码", "家电", "投影", "眼镜", "跨境", "出海", "amazon", "tiktok", "独立站", "软件", "saas", "互联网"]),
]

# 过滤低信息量泛词标签，保持智库检索标签高区分度
TAG_BLOCKLIST = {
    "", "热门", "上热门", "推荐", "日常",
    "品牌营销", "品牌策划", "营销策划", "品牌解读", "品牌拆解", "品牌思维",
    "商业思维", "营销思维", "品牌咨询", "品牌战略", "品牌策略", "品牌建设",
    "品牌增长", "营销策略", "营销洞察", "增长方法论", "品牌构建", "品牌建立",
    "品牌塑造", "品牌全案", "品牌价值", "品牌洞察", "商业模式", "顶层思维",
    "顶级思维", "品牌启示", "品牌营销拆解", "品牌教训",
    "品牌", "营销", "商业", "消费", "品牌故事", "品牌叙事", "品牌认知",
    "品牌定位", "品牌传播", "品牌形象", "品牌声量", "品牌增量", "市场洞察",
    "用户洞察", "用户需求", "产品思维", "品牌定位方法论", "增长", "转化",
    "美妆品牌", "茶饮品牌", "咖啡品牌", "护肤品牌", "服装品牌", "鞋履品牌", "箱包品牌", "运动品牌",
    "品牌护城河", "品牌资产", "新消费观察", "消费观察", "商业案例", "品牌案例", "营销案例",
    "持续创新", "行业趋势", "市场环境", "运营挑战", "电商", "美妆", "护肤", "咖啡",
    "品牌定位三问", "品牌全案策划", "品牌营销策略",
}

SECTOR_TAG_NAMES = {
    "咖啡与茶饮", "美妆与个护", "服饰与运动户外", "餐饮与本地生活",
    "快消与新消费", "数码科技与跨境", "品牌定位与增长方法论",
    "服饰运动", "服饰运动户外", "美妆个护", "快消新消费", "数码跨境",
    "美妆行业", "餐饮行业", "零售行业", "服装行业", "消费行业", "护肤行业",
}

TAG_SYNONYM_MAP: Dict[str, str] = {
    "情感连接": "情感共鸣",
    "情感共情": "情感共鸣",
    "深度共情": "情感共鸣",
    "品牌共情": "情感共鸣",
    "细分市场": "细分赛道",
    "细分领域": "细分赛道",
    "细分聚焦": "细分赛道",
    "细分定位": "差异化定位",
    "差异化壁垒": "差异化定位",
    "差异化": "差异化定位",
    "差异化竞争": "差异化定位",
    "私域流量": "私域运营",
    "私域流量池": "私域运营",
    "私域沉淀": "私域运营",
    "私域分层": "私域运营",
    "心智占领": "心智占位",
    "品牌心智": "心智占位",
    "用户心智": "心智占位",
    "消费者心智": "心智占位",
    "大单品策略": "大单品",
    "极致单品": "大单品",
    "大单品战略": "大单品",
    "会员体系": "会员复购",
    "复购闭环": "会员复购",
    "复购提升": "会员复购",
    "会员数字化": "数字化会员",
    "联营扩张": "联营模式",
    "直营商圈": "直营模式",
    "小红书": "小红书种草",
    "种草营销": "内容种草",
    "低价竞争": "价格战",
    "低价策略": "价格战",
    "国产美妆": "国货美妆",
    "国潮美妆": "国货美妆",
    "本土化营销": "本土化",
    "本土化创新": "本土化",
    "本土化调整": "本土化",
    "全渠道": "全渠道布局",
    "全渠道体验": "全渠道布局",
    "线上线下结合": "全渠道布局",
    "IP打造": "IP运营",
    "文化IP": "IP运营",
    "社群归属": "社群运营",
    "社群营销": "社群运营",
    "信任构建": "信任背书",
    "品牌信任": "信任背书",
    "信任资产": "信任背书",
    "品牌老化": "品牌年轻化",
    "功效研发": "功效护肤",
    "原创设计包袋": "原创设计",
}

KNOWN_COMPETITOR_BRANDS = {
    "星巴克", "瑞幸", "瑞幸咖啡", "库迪", "库迪咖啡", "Manner", "喜茶", "奈雪", "蜜雪冰城",
    "霸王茶姬", "茶颜悦色", "欧莱雅", "欧莱雅集团", "开云集团", "雅诗兰黛", "兰蔻", "香奈儿",
    "迪奥", "LV", "爱马仕", "耐克", "阿迪达斯", "lululemon", "始祖鸟", "安踏", "优衣库",
    "Zara", "Patagonia", "华熙生物", "韩束", "珀莱雅", "王老吉", "东方树叶", "农夫山泉",
    "苹果", "小米", "华为", "特斯拉", "海底捞", "麦当劳", "肯德基", "山姆", "胖东来",
    "亚玛芬体育", "无印良品", "MUJI", "阿迪", "简爱酸奶", "OLIPO", "山下有松",
}

HIGH_SIGNAL_TERM_RE = re.compile(
    r"(美妆|护肤|彩妆|防晒|口红|卸妆|面霜|精华|敏感肌|成分|医美|咖啡|茶饮|奶茶|火锅|餐饮|"
    r"户外|冲锋衣|运动|健身|瑜伽|包袋|鞋履|潮玩|盲盒|母婴|宠物|快时尚|国货|轻奢|白牌|"
    r"小红书|抖音|直播|私域|社群|下沉|出海|Z世代|白领|女性|中产|客单|高客单|平价|性价比|复购|种草|测评|联名|大单品)"
)

MAX_CORE_TAGS = 5
MAX_SEARCH_TERMS = 6


def sanitize_text(s: Any) -> str:
    """Normalize whitespace and leading punctuation in case study text."""
    text = str(s or "")
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"^[，,。、；;：:\-—|｜\s]+", "", text)
    return text.strip()


def normalize_tag_text(raw: Any) -> str:
    t = sanitize_text(raw).lstrip("#").strip()
    return TAG_SYNONYM_MAP.get(t, t)


def is_junk_tag(tag: str, is_prefix: bool = False) -> bool:
    if not tag or len(tag) < 2:
        return True
    if tag in TAG_BLOCKLIST or tag.lower() in TAG_BLOCKLIST or tag in SECTOR_TAG_NAMES:
        return True
    if not is_prefix:
        is_ascii = bool(re.fullmatch(r"[A-Za-z0-9 &\-'.+]+", tag))
        if is_ascii and len(tag) > 14:
            return True
        if not is_ascii and len(tag) > 8:
            return True
        if re.search(r"(同款|解读|拆解|启示|观察)", tag):
            return True
        if re.search(r"\d+(亿|万|平米|毫米|家门店|年)", tag):
            return True
        if re.fullmatch(r"[A-Za-z0-9_]+", tag) and len(tag) >= 10:
            return True
    return False


def refine_case_tags(
    title: str,
    raw_tags: List[str],
    doc_freq: Optional[Counter[str]] = None,
    max_tags: int = MAX_CORE_TAGS,
    max_search_terms: int = MAX_SEARCH_TERMS,
) -> Tuple[List[str], List[str]]:
    """Split noisy raw tags into <=5 crisp display/core tags + <=6 high-signal hidden search terms."""
    title_str = str(title or "").strip()
    title_low = title_str.lower()
    df_map = doc_freq or Counter()
    parts = [p.strip() for p in re.split(r"[·/]", title_str) if p.strip()]
    prefix = parts[0] if parts else ""
    pillars = [normalize_tag_text(p) for p in parts[1:]] if len(parts) > 1 else []

    core: List[str] = []
    seen_low = set()

    def add_core(candidate: str, is_prefix: bool = False) -> bool:
        tl = candidate.lower()
        if not candidate or tl in seen_low or is_junk_tag(candidate, is_prefix=is_prefix):
            return False
        if not is_prefix and candidate in KNOWN_COMPETITOR_BRANDS and tl not in title_low:
            return False
        for ex in core:
            exl = ex.lower()
            if (tl in exl or exl in tl) and len(ex) >= 2 and len(candidate) >= 2:
                return False
        core.append(candidate)
        seen_low.add(tl)
        return True

    # 1. Primary brand / topic from title prefix
    if prefix and prefix not in SECTOR_TAG_NAMES and prefix not in TAG_BLOCKLIST:
        add_core(normalize_tag_text(prefix), is_prefix=True)

    # 2. Core strategy pillars from title (prioritizing reusable taxonomy tags)
    pillar_cands = [
        (df_map[p], -idx, p)
        for idx, p in enumerate(pillars)
        if not is_junk_tag(p)
    ]
    pillar_cands.sort(reverse=True)
    for _, _, p in pillar_cands:
        if len(core) >= max_tags:
            break
        add_core(p)

    # 3. Fill remaining slots up to max_tags from clean early raw tags
    if len(core) < max_tags:
        fill_cands: List[Tuple[float, int, str]] = []
        for pos, raw_t in enumerate(raw_tags):
            t = normalize_tag_text(raw_t)
            if is_junk_tag(t):
                continue
            if t in KNOWN_COMPETITOR_BRANDS and t.lower() not in title_low:
                continue
            sc = (
                (2.5 if pos < 8 else 0.5)
                + min(4.0, df_map[t] * 0.25)
                + (2.0 if HIGH_SIGNAL_TERM_RE.search(t) else 0.0)
            )
            fill_cands.append((sc, -pos, t))
        fill_cands.sort(reverse=True)
        for _, _, t in fill_cands:
            if len(core) >= max_tags:
                break
            add_core(t)

    # 4. Build lean backend search_terms for recall (never displayed as UI tags)
    core_low = {c.lower() for c in core}
    st_cands: List[Tuple[float, int, str]] = []
    seen_st = set()
    for pos, raw_t in enumerate(raw_tags):
        t = normalize_tag_text(raw_t)
        tl = t.lower()
        if tl in core_low or tl in seen_st or tl in title_low or is_junk_tag(t):
            continue
        if t in KNOWN_COMPETITOR_BRANDS and tl not in title_low:
            continue
        seen_st.add(tl)
        sc = (
            (6.0 if HIGH_SIGNAL_TERM_RE.search(t) else 0.0)
            + min(4.0, df_map[t] * 0.4)
            + (1.5 if 2 <= len(t) <= 5 else 0.0)
            + (1.0 if pos < 12 else 0.0)
        )
        st_cands.append((sc, -pos, t))
    st_cands.sort(reverse=True)
    search_terms = [t for _, _, t in st_cands[:max_search_terms]]

    return core, search_terms


def _build_tag_doc_freq(records: List[Dict[str, Any]]) -> Counter[str]:
    df: Counter[str] = Counter()
    for r in records:
        title_str = str(r.get("title") or "")
        title_low = title_str.lower()
        parts = [p.strip() for p in re.split(r"[·/]", title_str) if p.strip()]
        seen = set()
        for raw_t in [*parts, *(r.get("tags") or []), *(r.get("search_terms") or [])]:
            t = normalize_tag_text(raw_t)
            if is_junk_tag(t):
                continue
            if t in KNOWN_COMPETITOR_BRANDS and t.lower() not in title_low:
                continue
            tl = t.lower()
            if tl not in seen:
                df[t] += 1
                seen.add(tl)
    return df


def prune_snapshot_tags(
    snapshot_path: Path = SNAPSHOT_PATH,
    max_tags: int = MAX_CORE_TAGS,
    max_search_terms: int = MAX_SEARCH_TERMS,
) -> Dict[str, Any]:
    """In-place safe cleanup of an existing brand_intel_snapshot.json to concise core tags + search_terms."""
    if not snapshot_path.is_file():
        raise FileNotFoundError(f"Snapshot not found: {snapshot_path}")
    raw_text = snapshot_path.read_text(encoding="utf-8")
    data = json.loads(raw_text)
    records = data.get("records") or []
    if not records:
        return {"total_cases": 0, "before_avg_tags": 0.0, "after_avg_tags": 0.0}

    # Save backup before modifying if backup doesn't exist yet
    bak_path = snapshot_path.parent / ".brand_intel_snapshot.bak.json"
    if not bak_path.exists():
        bak_tmp = bak_path.with_suffix(".json.tmp")
        bak_tmp.write_text(raw_text, encoding="utf-8")
        bak_tmp.replace(bak_path)

    before_counts = [len(r.get("tags") or []) for r in records]
    before_unique = len({t for r in records for t in (r.get("tags") or [])})
    df_map = _build_tag_doc_freq(records)

    after_counts: List[int] = []
    after_st_counts: List[int] = []
    for r in records:
        combined_raw = [*(r.get("tags") or []), *(r.get("search_terms") or [])]
        core, st = refine_case_tags(
            r.get("title") or "",
            combined_raw,
            doc_freq=df_map,
            max_tags=max_tags,
            max_search_terms=max_search_terms,
        )
        r["tags"] = core
        r["search_terms"] = st
        after_counts.append(len(core))
        after_st_counts.append(len(st))

    after_unique = len({t for r in records for t in (r.get("tags") or [])})
    data["schema_version"] = max(4, int(data.get("schema_version") or 3))
    data["updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    tmp_out = snapshot_path.with_suffix(".json.tmp")
    tmp_out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp_out.replace(snapshot_path)

    return {
        "total_cases": len(records),
        "before_avg_tags": round(sum(before_counts) / max(1, len(before_counts)), 2),
        "before_max_tags": max(before_counts, default=0),
        "before_unique_tags": before_unique,
        "after_avg_tags": round(sum(after_counts) / max(1, len(after_counts)), 2),
        "after_max_tags": max(after_counts, default=0),
        "after_unique_tags": after_unique,
        "after_avg_search_terms": round(sum(after_st_counts) / max(1, len(after_st_counts)), 2),
        "backup_path": str(bak_path),
    }


def _classify_sector(title: str, tags: List[str], content: str) -> str:
    head = (title + " " + " ".join(tags)).lower()
    best_sector = ""
    best_score = 0
    for sector, kws in SECTOR_RULES:
        sc = sum(3 for k in kws if k.lower() in head)
        if sc > best_score:
            best_score = sc
            best_sector = sector
    if best_score > 0:
        return best_sector

    body = content.lower()
    for sector, kws in SECTOR_RULES:
        sc = sum(1 for k in kws if k.lower() in body)
        if sc > best_score:
            best_score = sc
            best_sector = sector
    return best_sector if best_score >= 2 else "品牌定位与增长方法论"


def _normalize_chapters(raw_chapters: Any) -> List[Dict[str, Any]]:
    chapters: List[Dict[str, Any]] = []
    if not isinstance(raw_chapters, list):
        return chapters
    for c in raw_chapters:
        if not isinstance(c, dict):
            continue
        title = sanitize_text(c.get("title") or c.get("desc"))
        detail = sanitize_text(c.get("detail"))
        pts: List[Dict[str, str]] = []
        for p in c.get("points") or []:
            if not isinstance(p, dict):
                continue
            p_title = sanitize_text(p.get("title") or p.get("desc")).lstrip("・•· ")
            p_detail = sanitize_text(p.get("detail"))
            if p_title or p_detail:
                pts.append({"title": p_title, "detail": p_detail})
        if detail or pts or title:
            chapters.append({
                "title": title or "核心策略模块",
                "detail": detail,
                "points": pts,
            })
    return chapters


def _build_full_content(abstract: str, chapters: List[Dict[str, Any]], body: str = "") -> str:
    parts: List[str] = []
    if abstract:
        parts.append(f"【核心洞察】{abstract}")
    for idx, ch in enumerate(chapters, 1):
        line = f"{idx}. {ch['title']}"
        if ch.get("detail"):
            line += f"：{ch['detail']}"
        parts.append(line)
        for p in ch.get("points") or []:
            pt_line = f"  - {p['title']}：{p['detail']}" if p.get("title") and p.get("detail") else f"  - {p.get('title') or p.get('detail')}"
            parts.append(pt_line)
    if body:
        parts.append(f"【深度分析正文】\n{body.strip()}")
    return "\n".join(parts).strip()


def _compute_ref_score_and_tier(base_weight: int, content_chars: int) -> Tuple[int, str]:
    """Compute a 0-100 strategy reference score & S/A/B tier from case weight and depth."""
    weight_norm = min(70.0, math.log10(max(1, base_weight) + 1) * 16.5) if base_weight > 0 else 45.0
    depth_norm = min(30.0, (content_chars / 1000.0) * 26.0)
    score = max(35, min(99, int(round(weight_norm + depth_norm))))
    if score >= 78:
        tier = "S 级标杆案例"
    elif score >= 62:
        tier = "A 级精选案例"
    else:
        tier = "B 级实战参考"
    return score, tier


def ingest_data_dir(
    data_dir: Path = DATA_DIR,
    out_path: Path = SNAPSHOT_PATH,
) -> Dict[str, Any]:
    """Scan structured case JSON files (*_case.json / *_data.json) under data_dir and build the KB index."""
    json_files = sorted(
        {
            p
            for pattern in ("*_case.json", "*_data.json")
            for p in data_dir.rglob(pattern)
            if p.resolve() != out_path.resolve() and not p.name.startswith(".")
        }
    )
    if not json_files and out_path.exists():
        # Safety guard: never wipe an existing KB snapshot when no raw source files are present
        existing = json.loads(out_path.read_text(encoding="utf-8"))
        return {
            "scanned_files": 0,
            "total_cases": int(existing.get("count") or len(existing.get("records") or [])),
            "rich_cases": int(existing.get("rich_count") or 0),
            "transcribed_cases": int(existing.get("transcribed_count") or 0),
            "missing_chapter_cases": 0,
            "total_chars": int(existing.get("total_chars") or 0),
            "sectors": existing.get("sectors") or {},
            "errors": 0,
            "output_path": str(out_path),
            "note": "no new case files found; kept existing KB intact",
        }

    raw_items: List[Dict[str, Any]] = []
    errors = 0
    for jp in json_files:
        try:
            raw = json.loads(jp.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                raw_items.append({"_path": jp, **raw})
        except Exception:
            errors += 1

    df_map = _build_tag_doc_freq(raw_items)
    records_by_key: Dict[str, Dict[str, Any]] = {}

    for raw in raw_items:
        jp: Path = raw["_path"]
        case_key = str(raw.get("id") or jp.stem)
        title = sanitize_text(raw.get("title") or jp.stem)[:90] or "品牌增长案例拆解"
        raw_tags = [str(t) for t in (raw.get("tags") or []) if str(t).strip()]
        core_tags, search_terms = refine_case_tags(title, raw_tags, doc_freq=df_map)

        date_str = str(raw.get("date") or "")
        if not date_str:
            m = re.match(r"(\d{4}-\d{2}-\d{2})", jp.name)
            date_str = m.group(1) if m else dt.datetime.now().strftime("%Y-%m-%d")

        abstract = sanitize_text(raw.get("abstract") or raw.get("summary") or "")
        chapters = _normalize_chapters(raw.get("chapters"))
        body = sanitize_text(raw.get("body") or raw.get("transcript") or "")
        full_content = sanitize_text(raw.get("full_content")) or _build_full_content(abstract, chapters, body)
        content_chars = len(full_content)

        sector = sanitize_text(raw.get("sector")) or _classify_sector(title, [*core_tags, *search_terms], full_content)
        if raw.get("ref_score") is not None:
            ref_score = max(35, min(99, int(raw["ref_score"])))
            quality_tier = str(
                raw.get("quality_tier")
                or ("S 级标杆案例" if ref_score >= 78 else ("A 级精选案例" if ref_score >= 62 else "B 级实战参考"))
            )
        else:
            ref_score, quality_tier = _compute_ref_score_and_tier(int(raw.get("weight") or 0), content_chars)

        entry = {
            "date": date_str,
            "sector": sector,
            "title": title,
            "tags": core_tags,
            "search_terms": search_terms,
            "ref_score": ref_score,
            "quality_tier": quality_tier,
            "abstract": abstract,
            "chapters": chapters,
            "has_transcript": bool(body),
            "transcript": body,
            "full_content": full_content,
            "content_chars": content_chars,
            "has_rich_content": content_chars >= 40,
        }
        prev = records_by_key.get(case_key)
        if prev is None or entry["content_chars"] > prev["content_chars"]:
            records_by_key[case_key] = entry

    ordered = sorted(
        records_by_key.values(),
        key=lambda r: (r["ref_score"], r["content_chars"], r["date"]),
        reverse=True,
    )
    public_records = [{"id": f"CASE-{idx:03d}", **item} for idx, item in enumerate(ordered, 1)]

    if not public_records and out_path.exists():
        try:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
            if existing.get("records"):
                return {
                    "scanned_files": len(json_files),
                    "total_cases": int(existing.get("count") or len(existing.get("records") or [])),
                    "rich_cases": int(existing.get("rich_count") or 0),
                    "transcribed_cases": int(existing.get("transcribed_count") or 0),
                    "missing_chapter_cases": 0,
                    "total_chars": int(existing.get("total_chars") or 0),
                    "sectors": existing.get("sectors") or {},
                    "errors": errors,
                    "output_path": str(out_path),
                    "note": "no valid records parsed; kept existing KB intact",
                }
        except Exception:
            pass

    sector_counts = Counter(r["sector"] for r in public_records)
    rich_count = sum(1 for r in public_records if r["has_rich_content"])
    transcribed_count = sum(1 for r in public_records if r["has_transcript"])
    total_chars = sum(r["content_chars"] for r in public_records)

    payload = {
        "schema_version": 4,
        "source": "pulsemkt_strategy_kb",
        "updated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(public_records),
        "rich_count": rich_count,
        "transcribed_count": transcribed_count,
        "total_chars": total_chars,
        "sectors": dict(sector_counts),
        "records": public_records,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw_payload = json.dumps(payload, ensure_ascii=False)
    tmp_out = out_path.with_suffix(".json.tmp")
    tmp_out.write_text(raw_payload, encoding="utf-8")
    tmp_out.replace(out_path)
    if public_records:
        bak_path = out_path.parent / ".brand_intel_snapshot.bak.json"
        bak_tmp = bak_path.with_suffix(".json.tmp")
        bak_tmp.write_text(raw_payload, encoding="utf-8")
        bak_tmp.replace(bak_path)

    return {
        "scanned_files": len(json_files),
        "total_cases": len(public_records),
        "rich_cases": rich_count,
        "transcribed_cases": transcribed_count,
        "missing_chapter_cases": len(public_records) - rich_count,
        "total_chars": total_chars,
        "sectors": dict(sector_counts),
        "errors": errors,
        "output_path": str(out_path),
    }


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="PulseMKT 商业案例智库入库与标签精简工具")
    ap.add_argument("--prune-tags", action="store_true", help="就地精简现有 brand_intel_snapshot.json 的标签（每篇上限 5 个核心标签）")
    cli_args = ap.parse_args()
    summary = prune_snapshot_tags() if cli_args.prune_tags else ingest_data_dir()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
