""""日报"聚合层：把逐条事件合成一份可读的、按主题分组的每日简报。

目标：不是"新闻列表"，而是"一份日报"——先今日综述，再按主题分组，
每条精炼为一句话（标题 + 核心事实 + 分歧/盲区），最后汇总报道盲区。
默认只展开"印证度最高"的前 N 条，其余收进"其它事件"一行式。
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from urllib.parse import quote

from pydantic import BaseModel, Field

from ..models.report import FactStatement, StructuredReport

MAX_ITEMS = 12  # 主报告展开的事件数上限

CATEGORY_EN = {
    "国际政治": "International Politics", "经济与市场": "Economy & Markets", "科技与AI": "Tech & AI",
    "气候与环境": "Climate & Environment", "安全与冲突": "Security & Conflict", "社会与公共政策": "Society & Policy",
    "文化体育": "Culture & Sports", "未分类": "Uncategorized",
}


class DailyItem(BaseModel):
    headline: str
    event_id: str
    category: str
    summary: str = ""
    summary_zh: str = ""
    left_focus: str = ""
    left_zh: str = ""
    right_focus: str = ""
    right_zh: str = ""
    blindspot: str = ""
    blindspot_zh: str = ""
    headline_zh: str = ""
    single_source: bool = False
    source_count: int = 0
    coverage: str = ""
    preferred_sources: list[str] = Field(default_factory=list)
    facts: list[FactStatement] = Field(default_factory=list)
    corroborated_count: int = 0
    partisan_outlets: tuple[int, int] = (0, 0)


class CategorySection(BaseModel):
    category: str
    items: list[DailyItem] = Field(default_factory=list)


class DailyReport(BaseModel):
    date: date
    event_count: int = 0
    shown_count: int = 0
    source_total: int = 0
    lead_paragraph: str = ""
    top_stories: list[DailyItem] = Field(default_factory=list)
    sections: list[CategorySection] = Field(default_factory=list)
    more_items: list[DailyItem] = Field(default_factory=list)
    reporting_gaps: list[str] = Field(default_factory=list)
    generated_at: str = ""
    feature: str = ""
    feature_zh: str = ""
    lead_zh: str = ""
    tracking: list[str] = Field(default_factory=list)


def _to_item(r: StructuredReport, source_weights: dict | None = None) -> DailyItem:
    facts = r.verified_facts
    corroborated = sum(not f.single_source_claim for f in facts)
    source_weights = source_weights or {}
    pref = [
        s.name for s in sorted(r.sources, key=lambda s: -source_weights.get(s.name, 0.0))
        if source_weights.get(s.name, 0.0) > 0
    ][:3]
    return DailyItem(
        headline=r.headline, event_id=r.event_id, category=r.category,
        headline_zh=r.headline_zh,
        preferred_sources=pref,
        summary=(r.summary or "").strip(),
        left_focus=r.perspectives_divergence.left_leaning_focus or "",
        right_focus=r.perspectives_divergence.right_leaning_focus or "",
        blindspot=r.perspectives_divergence.blindspot_warning or "",
        single_source=corroborated == 0,
        source_count=len({s.name for s in r.sources}),
        facts=facts[:3],
        corroborated_count=corroborated,
        partisan_outlets=(
            sum(s.bias.side == "left_leaning" for s in r.sources),
            sum(s.bias.side == "right_leaning" for s in r.sources),
        ),
        coverage=(
            f"中心 {r.perspectives_divergence.center_coverage} / 左 {r.perspectives_divergence.left_coverage} / "
            f"右 {r.perspectives_divergence.right_coverage}"
        ),
    )


def _item_score(it: DailyItem) -> tuple:
    # 印证度：来源多且非"单方"靠前
    return (-it.corroborated_count, -it.source_count, it.event_id)


def _lead_paragraph_zh(daily: DailyReport) -> str:
    return f"本期整理 {daily.event_count} 条事件，涉及 {daily.source_total} 家媒体。"


def _lead_paragraph(daily: DailyReport) -> str:
    return f"This edition covers {daily.event_count} events reported by {daily.source_total} outlets."


def build_daily_report(reports: list[StructuredReport], generated_at: str, max_items: int = MAX_ITEMS, source_weights: dict | None = None) -> DailyReport:
    items = [_to_item(r, source_weights) for r in reports]
    items.sort(key=_item_score)
    shown = items[:max_items]
    more = items[max_items:]

    by_cat: dict[str, list[DailyItem]] = {}
    for it in shown:
        by_cat.setdefault(it.category, []).append(it)
    sections = []
    for cat, cat_items in sorted(by_cat.items(), key=lambda kv: -len(kv[1])):
        cat_items = sorted(cat_items, key=_item_score)
        sections.append(CategorySection(category=cat, items=cat_items))

    gaps: list[str] = []
    for r in reports:
        g = r.perspectives_divergence.blindspot_warning
        if g and g not in gaps and "样本过少" not in g:
            gaps.append(g)

    daily = DailyReport(
        date=reports[0].date if reports else datetime.now(timezone.utc).date(),
        event_count=len(reports),
        shown_count=len(shown),
        source_total=len({s.name for r in reports for s in r.sources}),
        top_stories=shown[:5],
        sections=sections,
        more_items=more,
        reporting_gaps=gaps[:6],
        generated_at=generated_at,
    )
    daily.lead_paragraph = _lead_paragraph(daily)
    daily.lead_zh = _lead_paragraph_zh(daily)
    return daily


def _plain(text: str) -> str:
    return " ".join(text.split()).replace("<", "&lt;").replace(">", "&gt;").replace("[", "\\[")


def _headline(item: DailyItem, lang: str) -> str:
    return _plain(item.headline_zh or item.headline if lang == "zh" else item.headline)


def render_daily_report_md(daily: DailyReport, lang: str = "zh") -> str:
    en = lang == "en"
    title = "Neutral Daily Report" if en else "中立客观日报"
    lines = [f"# {title} · {daily.date.isoformat()}", "", daily.lead_paragraph if en else daily.lead_zh, ""]
    if not en and any(
        not item.headline_zh or any(not f.text_zh for f in item.facts)
        for item in [it for sec in daily.sections for it in sec.items] + daily.more_items[:12]
    ):
        lines.extend(["部分条目保留英文原文。", ""])
    if daily.top_stories:
        lines.append("## Top stories" if en else "## 今日要点")
        for item in daily.top_stories:
            label = f"Section: {CATEGORY_EN.get(item.category, item.category)}" if en else f"见{item.category}"
            lines.append(f"- {_headline(item, lang)} · {label}")
        lines.append("")
    for section in daily.sections:
        category = CATEGORY_EN.get(section.category, section.category) if en else section.category
        lines.extend([f"## {category}", ""])
        for item in section.items:
            lines.extend([f"### {_headline(item, lang)}", ""])
            for fact in item.facts:
                text = _plain(fact.text if en else fact.text_zh or fact.text)
                status = (
                    ("Single outlet" if fact.single_source_claim else "Multiple outlets") if en
                    else ("单一媒体报道" if fact.single_source_claim else "多家媒体报道")
                )
                ordered = sorted(
                    fact.quote_spans,
                    key=lambda q: item.preferred_sources.index(q.source_name)
                    if q.source_name in item.preferred_sources else len(item.preferred_sources),
                )
                links = ", ".join(
                    f"[{_plain(q.source_name)}](<{quote(q.url, safe=':/?#[]@!$&()*+,;=%')}>)"
                    for q in ordered if q.url.startswith(("https://", "http://"))
                    and not any(c.isspace() for c in q.url)
                )
                lines.append(f"- {text} ({status}{': ' + links if links else ''})")
            left, right = item.partisan_outlets
            if left or right:
                lines.append(
                    f"Outlets sampled · Left {left} / Right {right}" if en
                    else f"样本覆盖 · 左倾 {left} 家 / 右倾 {right} 家"
                )
            lines.append("")
    if daily.more_items:
        lines.append(f"## {'More events' if en else '其他事件'}")
        for item in daily.more_items[:12]:
            lines.append(f"- {_headline(item, lang)}")
        lines.append("")
    if daily.tracking:
        lines.append("## " + ("Event tracking" if en else "事件追踪"))
        lines.extend(daily.tracking)
        lines.append("")
    return "\n".join(lines)
