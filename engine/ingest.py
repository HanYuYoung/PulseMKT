"""PulseMKT — 商业策略案例智库解析与去痕入库引擎

将 `data/` 目录下的原始素材解析、清洗、脱敏并按行业赛道归档为内部商业案例知识库：
1. 彻底清除外部来源/博主名称、口播引流话术、平台标签，统一编号为 `CASE-001` ...
2. 自动归类到 7 大行业赛道（咖啡与茶饮、美妆与个护、服饰与运动户外、餐饮与本地生活、快消与新消费、数码科技与跨境、品牌定位与增长方法论）
3. 融合 `data/.transcripts/<source_id>.json` 中的离线语音转写文本与 DeepSeek 结构化洗稿结果
4. 仅在内部私有文件 `data/.media_index.json` 维护本地音视频路径映射（供离线转写脚本使用），对外知识库 `data/brand_intel_snapshot.json` 不暴露任何原始目录、视频路径或外部账号信息

支持命令行直接运行：
    python -m engine.ingest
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
MEDIA_INDEX_PATH = DATA_DIR / ".media_index.json"
TRANSCRIPTS_DIR = DATA_DIR / ".transcripts"

EXCLUDED_AUTHOR_KEYWORDS: Tuple[str, ...] = ()

# Industry sector taxonomy (replaces third-party creator grouping completely)
SECTOR_RULES: List[Tuple[str, List[str]]] = [
    ("咖啡与茶饮", ["咖啡", "瑞幸", "库迪", "星巴克", "喜茶", "霸王茶姬", "蜜雪", "茶饮", "奶茶", "椰子水", "三号椰", "三立方", "gaga", "grid", "costa", "柠檬茶", "茶百道", "古茗", "沪上阿姨", "手冲", "拿铁", "美式"]),
    ("美妆与个护", ["美妆", "护肤", "彩妆", "珀莱雅", "韩束", "修丽可", "半亩花田", "面霜", "精华", "口红", "防晒", "洗发", "护发", "美护", "抗衰", "香薰", "香水", "花西子", "橘朵", "毛戈平", "dpdp", "欧莱雅", "兰蔻"]),
    ("服饰与运动户外", ["服饰", "服装", "鞋", "运动", "户外", "健身", "瑜伽", "lululemon", "始祖鸟", "耐克", "nike", "阿迪", "优衣库", "蕉下", "凯乐石", "迪桑特", "拉夫劳伦", "美力城", "波司登", "安踏", "李宁", "山下有松", "包袋", "箱包", "轻奢", "古良吉吉", "裘真", "羽绒服", "冲锋衣"]),
    ("餐饮与本地生活", ["餐饮", "火锅", "海底捞", "老乡鸡", "西贝", "呷哺", "猪脚饭", "快餐", "酒店", "亚朵", "青旅", "民宿", "外卖", "门店", "加盟", "餐厅", "面馆", "烘焙", "烧烤", "小酒馆", "旅游", "文旅"]),
    ("快消与新消费", ["快消", "饮品", "农夫山泉", "东鹏", "元气森林", "乐事", "薯片", "方便面", "零食", "山姆", "胖东来", "泡泡玛特", "盲盒", "潮玩", "母婴", "宠物", "零售", "商超", "便利店", "食品", "牛奶", "一鸣", "雪糕", "啤酒", "白酒"]),
    ("数码科技与跨境", ["苹果", "apple", "小米", "华为", "特斯拉", "汽车", "新能源", "手机", "ai", "智能", "硬件", "数码", "家电", "投影", "眼镜", "跨境", "出海", "amazon", "tiktok", "独立站", "软件", "saas", "互联网"]),
]

# Patterns stripped from titles, abstracts, chapters, and transcripts to keep internal case studies clean
WATERMARK_PATTERNS = [
    r"一期拆解一个品牌[（(][^）)]*[）)]",
    r"一期拆解一个品牌",
    r"VOL\.?\s*\d+",
    r"大家好[，,。！!\s]*我是[^，,。！!\n]{1,12}",
    r"(记得|别忘了|欢迎|麻烦)(点赞|关注|收藏|转发|三连)[^，,。！!\n]{0,18}",
    r"(点赞收藏|一键三连|点个关注|点个赞|关注我|关注一下)",
    r"(我们)?下期(再见|继续|见)[^，,。！!\n]{0,14}",
    r"评论区(告诉我|聊聊|见|扣|留言)[^，,。！!\n]{0,18}",
    r"掘金计划\d*",
]
WATERMARK_RE = re.compile("|".join(WATERMARK_PATTERNS), re.IGNORECASE)

TAG_BLOCKLIST = {
    "", "热门", "上热门", "推荐", "日常", "掘金计划2025", "掘金计划", "vibecoding大赏",
    "品牌营销", "品牌策划", "营销策划", "品牌解读", "品牌拆解", "品牌思维",
    "商业思维", "营销思维", "品牌咨询", "品牌战略", "品牌策略", "品牌建设",
    "品牌增长", "营销策略", "营销洞察", "增长方法论", "品牌构建", "品牌建立",
    "品牌塑造", "品牌全案", "品牌价值", "品牌洞察", "商业模式", "顶层思维",
    "顶级思维", "品牌启示", "品牌营销拆解", "广告拉片解读", "品牌教训",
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
        if re.search(r"(同款|大赏|挑战赛|拉片|解读|拆解|启示|观察|踩点)", tag):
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


def sanitize_text(s: Any) -> str:
    """Remove creator names, video-platform catchphrases, and redundant whitespace."""
    text = str(s or "")
    text = WATERMARK_RE.sub("", text)
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"^[，,。、；;：:\-—|｜\s]+", "", text)
    return text.strip()


def _clean_title(item_title: str, desc: str, fallback: str) -> str:
    base = item_title or re.sub(r"#\S+", "", desc or "")
    base = sanitize_text(base)
    base = re.sub(r"\s+", " ", base).strip(" -_|｜：:")
    return base[:90] if base else sanitize_text(fallback)[:80] or "品牌增长案例拆解"


def _extract_tags(raw: Dict[str, Any]) -> List[str]:
    tags: List[str] = []
    for item in raw.get("text_extra") or []:
        if isinstance(item, dict):
            h = sanitize_text(item.get("hashtag_name")).lstrip("#")
            if h and h.lower() not in TAG_BLOCKLIST and len(h) <= 14 and h not in tags:
                tags.append(h)
    desc = str(raw.get("desc") or "")
    for m in re.findall(r"#([^\s#]+)", desc):
        m = sanitize_text(m).lstrip("#")
        if m and m.lower() not in TAG_BLOCKLIST and len(m) <= 14 and m not in tags:
            tags.append(m)
    return tags[:10]


def _classify_sector(title: str, tags: List[str], content: str) -> str:
    # Check title + tags first with higher priority, then full content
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


def _extract_date(raw: Dict[str, Any], json_path: Path) -> str:
    ct = raw.get("create_time")
    if isinstance(ct, (int, float)) and ct > 1_000_000_000:
        try:
            return dt.datetime.fromtimestamp(ct).strftime("%Y-%m-%d")
        except (OSError, ValueError, OverflowError):
            pass
    m = re.match(r"(\d{4}-\d{2}-\d{2})", json_path.name)
    return m.group(1) if m else ""


def _chapter_text_len(chapters: List[Dict[str, Any]]) -> int:
    total = 0
    for c in chapters or []:
        if not isinstance(c, dict):
            continue
        total += len(str(c.get("desc") or "")) + len(str(c.get("detail") or ""))
        for p in c.get("points") or []:
            if isinstance(p, dict):
                total += len(str(p.get("desc") or "")) + len(str(p.get("detail") or ""))
    return total


def _extract_structured_content(raw: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]]]:
    rec_info = raw.get("recommend_chapter_info") if isinstance(raw.get("recommend_chapter_info"), dict) else {}
    abstract = sanitize_text(raw.get("chapter_abstract")) or sanitize_text(rec_info.get("chapter_abstract"))

    cl = raw.get("chapter_list") or []
    rl = rec_info.get("recommend_chapter_list") or []
    raw_chapters = rl if _chapter_text_len(rl) > _chapter_text_len(cl) else cl

    chapters: List[Dict[str, Any]] = []
    for c in raw_chapters or []:
        if not isinstance(c, dict):
            continue
        title = sanitize_text(c.get("desc"))
        detail = sanitize_text(c.get("detail"))

        pts: List[Dict[str, str]] = []
        for p in c.get("points") or []:
            if not isinstance(p, dict):
                continue
            p_title = sanitize_text(p.get("desc")).lstrip("・•· ")
            p_detail = sanitize_text(p.get("detail"))
            if p_title or p_detail:
                pts.append({"title": p_title, "detail": p_detail})

        if detail or pts or (title and title not in ("引言", "开场", "结尾", "结语")):
            chapters.append({
                "title": title or "核心策略模块",
                "detail": detail,
                "points": pts,
            })

    return abstract, chapters


def _build_full_content(abstract: str, chapters: List[Dict[str, Any]], transcript: str = "") -> str:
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
    if transcript:
        parts.append(f"【完整案例实录整理】\n{transcript.strip()}")
    return "\n".join(parts).strip()


def _find_sibling_media(json_path: Path, data_dir: Path) -> Dict[str, str]:
    parent = json_path.parent
    stem = json_path.name[:-len("_data.json")] if json_path.name.endswith("_data.json") else json_path.stem
    siblings = [f for f in parent.iterdir() if f.is_file() and f != json_path]
    prefix = stem[:48]
    media: Dict[str, str] = {}

    def rel(p: Path) -> str:
        return p.relative_to(data_dir).as_posix()

    for ext_key, exts in (("video", (".mp4", ".mov")), ("audio", (".mp3", ".m4a", ".wav"))):
        matched: Optional[Path] = None
        for f in siblings:
            if f.suffix.lower() in exts and (f.name.startswith(stem) or f.name.startswith(prefix)):
                matched = f
                break
        if matched is None and parent != data_dir:
            json_siblings = [f for f in parent.iterdir() if f.is_file() and f.name.endswith("_data.json")]
            if len(json_siblings) == 1:
                for f in siblings:
                    if f.suffix.lower() in exts:
                        matched = f
                        break
        if matched is not None:
            media[ext_key] = rel(matched)
    return media


CLEAN_TITLES_PATH = TRANSCRIPTS_DIR / "clean_titles.json"
CASE_KEYWORDS_PATH = TRANSCRIPTS_DIR / "case_keywords.json"


def _load_clean_titles() -> Dict[str, str]:
    if not CLEAN_TITLES_PATH.is_file():
        return {}
    try:
        d = json.loads(CLEAN_TITLES_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _load_case_keywords() -> Dict[str, List[str]]:
    if not CASE_KEYWORDS_PATH.is_file():
        return {}
    try:
        d = json.loads(CASE_KEYWORDS_PATH.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _load_transcript_cache(source_id: str) -> Dict[str, Any]:
    """Load offline GPU transcript + optional DeepSeek distilled chapters from data/.transcripts/."""
    p = TRANSCRIPTS_DIR / f"{source_id}.json"
    if not p.is_file():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _compute_ref_score_and_tier(raw_heat: int, content_chars: int) -> Tuple[int, str]:
    """Normalize raw popularity + analytical depth into a proprietary 0-100 strategy index & S/A/B tier."""
    heat_norm = min(70.0, math.log10(max(1, raw_heat) + 1) * 16.5) if raw_heat > 0 else 10.0
    depth_norm = min(30.0, (content_chars / 1000.0) * 26.0)
    score = max(35, min(99, int(round(heat_norm + depth_norm))))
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
    media_index_path: Path = MEDIA_INDEX_PATH,
) -> Dict[str, Any]:
    """Scan all *_data.json files + .transcripts/ under data_dir and build the white-labeled KB."""
    json_files = sorted(data_dir.rglob("*_data.json"))
    if not json_files and out_path.exists():
        # Safety guard: never wipe an existing KB if raw folders were removed to save space
        existing = json.loads(out_path.read_text(encoding="utf-8"))
        return {
            "scanned_files": 0,
            "total_cases": int(existing.get("count") or len(existing.get("records") or [])),
            "rich_cases": int(existing.get("rich_count") or 0),
            "transcribed_cases": int(existing.get("transcribed_count") or 0),
            "missing_chapter_cases": 0,
            "total_chars": int(existing.get("total_chars") or 0),
            "sectors": existing.get("sectors") or {},
            "skipped_excluded": 0,
            "errors": 0,
            "output_path": str(out_path),
            "note": "raw source folders absent; kept existing KB intact",
        }
    clean_titles = _load_clean_titles()
    case_keywords = _load_case_keywords()

    temp_by_source_id: Dict[str, Dict[str, Any]] = {}
    skipped_excluded = 0
    errors = 0

    for jp in json_files:
        try:
            raw = json.loads(jp.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                continue
        except Exception:
            errors += 1
            continue

        author_obj = raw.get("author") if isinstance(raw.get("author"), dict) else {}
        rel_parts = jp.relative_to(data_dir).parts
        raw_author = str(author_obj.get("nickname") or (rel_parts[0] if len(rel_parts) > 1 else ""))
        if any(ex in raw_author for ex in EXCLUDED_AUTHOR_KEYWORDS):
            skipped_excluded += 1
            continue

        source_id = str(raw.get("aweme_id") or jp.stem)
        desc = str(raw.get("desc") or "").strip()
        title = sanitize_text(clean_titles.get(source_id) or "") or _clean_title(str(raw.get("item_title") or ""), desc, jp.stem)
        tags = _extract_tags(raw)
        extra_kws = case_keywords.get(source_id) or []
        if isinstance(extra_kws, list) and extra_kws:
            merged_tags: List[str] = []
            for kw in [*extra_kws, *tags]:
                k = sanitize_text(kw).lstrip("#").strip()
                if k and k.lower() not in TAG_BLOCKLIST and len(k) <= 14 and k not in merged_tags:
                    merged_tags.append(k)
            tags = merged_tags[:22]
        core_tags, search_terms = refine_case_tags(title, tags)
        date_str = _extract_date(raw, jp)

        dur_ms = raw.get("duration") or (raw.get("video") or {}).get("duration") or 0
        try:
            duration_sec = max(0, int(dur_ms) // 1000)
        except (TypeError, ValueError):
            duration_sec = 0

        st = raw.get("statistics") if isinstance(raw.get("statistics"), dict) else {}
        raw_heat = (
            int(st.get("digg_count") or 0)
            + int(st.get("collect_count") or 0) * 2
            + int(st.get("share_count") or 0) * 3
            + int(st.get("comment_count") or 0) * 2
        )

        abstract, chapters = _extract_structured_content(raw)
        media = _find_sibling_media(jp, data_dir)

        # Merge offline GPU transcription & optional DeepSeek distilled chapters if available
        tr_data = _load_transcript_cache(source_id)
        transcript = sanitize_text(tr_data.get("clean_transcript") or tr_data.get("transcript") or "")
        if tr_data.get("distilled_abstract") and (not abstract or len(tr_data["distilled_abstract"]) > len(abstract)):
            abstract = sanitize_text(tr_data["distilled_abstract"])
        if isinstance(tr_data.get("distilled_chapters"), list) and tr_data["distilled_chapters"]:
            if not chapters or len(tr_data["distilled_chapters"]) >= len(chapters):
                chapters = [
                    {
                        "title": sanitize_text(c.get("title")),
                        "detail": sanitize_text(c.get("detail")),
                        "points": [
                            {"title": sanitize_text(p.get("title")), "detail": sanitize_text(p.get("detail"))}
                            for p in (c.get("points") or [])
                            if isinstance(p, dict)
                        ],
                    }
                    for c in tr_data["distilled_chapters"]
                    if isinstance(c, dict) and (c.get("title") or c.get("detail"))
                ]

        full_content = _build_full_content(abstract, chapters, transcript)
        content_chars = len(full_content)
        sector = _classify_sector(title, [*core_tags, *search_terms], full_content)
        ref_score, quality_tier = _compute_ref_score_and_tier(raw_heat, content_chars)

        entry = {
            "_source_id": source_id,
            "_raw_heat": raw_heat,
            "_media": media,
            "_duration_sec": duration_sec,
            "date": date_str,
            "sector": sector,
            "title": title,
            "tags": core_tags,
            "search_terms": search_terms,
            "ref_score": ref_score,
            "quality_tier": quality_tier,
            "abstract": abstract,
            "chapters": chapters,
            "has_transcript": bool(transcript),
            "transcript": transcript,
            "full_content": full_content,
            "content_chars": content_chars,
            "has_rich_content": content_chars >= 40,
        }

        prev = temp_by_source_id.get(source_id)
        if prev is None or entry["content_chars"] > prev["content_chars"] or entry["_raw_heat"] > prev["_raw_heat"]:
            temp_by_source_id[source_id] = entry

    ordered = sorted(
        temp_by_source_id.values(),
        key=lambda r: (r["_raw_heat"], r["content_chars"], r["date"]),
        reverse=True,
    )

    public_records: List[Dict[str, Any]] = []
    private_media_index: List[Dict[str, Any]] = []

    for idx, item in enumerate(ordered, 1):
        case_code = f"CASE-{idx:03d}"
        source_id = item.pop("_source_id")
        raw_heat = item.pop("_raw_heat")
        media = item.pop("_media")
        dur_sec = item.pop("_duration_sec")

        pub = {"id": case_code, **item}
        public_records.append(pub)
        private_media_index.append({
            "case_id": case_code,
            "source_id": source_id,
            "title": pub["title"],
            "sector": pub["sector"],
            "raw_heat": raw_heat,
            "duration_sec": dur_sec,
            "has_chapters": bool(pub["chapters"]),
            "has_transcript": pub["has_transcript"],
            "audio": media.get("audio", ""),
            "video": media.get("video", ""),
        })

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

    # Second safety guard: never replace a non-empty KB with 0 records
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
                    "skipped_excluded": skipped_excluded,
                    "errors": errors,
                    "output_path": str(out_path),
                    "note": "no valid records parsed; kept existing KB intact",
                }
        except Exception:
            pass

    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw_payload = json.dumps(payload, ensure_ascii=False)
    tmp_out = out_path.with_suffix(".json.tmp")
    tmp_out.write_text(raw_payload, encoding="utf-8")
    tmp_out.replace(out_path)
    if public_records:
        # Automatic hidden backup copy so accidental wipes can always be restored
        bak_path = out_path.parent / ".brand_intel_snapshot.bak.json"
        bak_tmp = bak_path.with_suffix(".json.tmp")
        bak_tmp.write_text(raw_payload, encoding="utf-8")
        bak_tmp.replace(bak_path)
    media_index_path.parent.mkdir(parents=True, exist_ok=True)
    media_tmp = media_index_path.with_suffix(".json.tmp")
    media_tmp.write_text(json.dumps({"items": private_media_index}, ensure_ascii=False, indent=2), encoding="utf-8")
    media_tmp.replace(media_index_path)

    return {
        "scanned_files": len(json_files),
        "total_cases": len(public_records),
        "rich_cases": rich_count,
        "transcribed_cases": transcribed_count,
        "missing_chapter_cases": len(public_records) - rich_count,
        "total_chars": total_chars,
        "sectors": dict(sector_counts),
        "skipped_excluded": skipped_excluded,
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
