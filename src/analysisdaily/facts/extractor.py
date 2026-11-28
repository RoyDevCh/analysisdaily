"""最大公约数事实提取（Common Denominator Facts）。

护城河二 + 需求"3. 事实交叉核验"：
- 只把"多个来源共同承认"的事实作为核心事实；
- 单一（偏）来源声称 → 标注 single_source_claim=True；
- 每条事实携带原文 QuoteSpan 作为证据。

分组要求文本相似并共享数字或实体。出现明确不同的数字或否定时分别保留。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from ..clustering.embedder import Embedder
from ..models.raw import EventCluster
from ..models.report import BiasLabel, FactStatement, QuoteSpan
from .subjectivity import is_clean_fact, is_factual, split_sentences

SIM_THRESHOLD = 0.40

_NUMBER_RE = re.compile(r"(?<![A-Za-z])[\d]+(?:[.,]\d+)?(?:\s?(?:billion|million|percent|%|bn|mln))?", re.IGNORECASE)
_ENTITY_RE = re.compile(r"\b[A-Z][a-z]+(?:\s[A-Z][a-z]+){0,2}\b")
_NEGATION_RE = re.compile(r"\b(?:not|no|never|denied|denies|without)\b|n't\b", re.IGNORECASE)


@dataclass
class _Sent:
    text: str
    source_name: str
    url: str
    weight: float
    bias: BiasLabel


def _anchors(text: str) -> set[str]:
    a: set[str] = set()
    for m in _NUMBER_RE.findall(text):
        a.add(m.lower().replace(" ", ""))
    for e in _ENTITY_RE.findall(text):
        a.add(e.lower())
    return a


def _gather_sentences(cluster: EventCluster) -> list[_Sent]:
    out: list[_Sent] = []
    for a in cluster.articles:
        for s in split_sentences(a.content or a.summary or a.title):
            if is_factual(s) and is_clean_fact(s) and len(s) <= 400:
                out.append(_Sent(s, a.source_name, a.url, a.bias.fact_weight, a.bias))
    return out


def _group(sents: list[_Sent], vecs: np.ndarray) -> list[list[int]]:
    """仅把相近且有一致锚点的陈述放在同一事实组。"""
    n = len(sents)
    sim = vecs @ vecs.T
    anchors = [_anchors(s.text) for s in sents]
    numbers = [set(_NUMBER_RE.findall(s.text.lower())) for s in sents]
    negated = [bool(_NEGATION_RE.search(s.text)) for s in sents]
    groups: list[list[int]] = []
    used = [False] * n
    for i in range(n):
        if used[i]:
            continue
        members = [i]
        for j in range(i + 1, n):
            if used[j]:
                continue
            if all(
                sim[m, j] >= SIM_THRESHOLD
                and anchors[m] & anchors[j]
                and numbers[m] == numbers[j]
                and negated[m] == negated[j]
                for m in members
            ):
                members.append(j)
        for m in members:
            used[m] = True
        groups.append(members)
    return groups


def extract_facts(cluster: EventCluster, embedder: Embedder, max_facts: int = 5) -> list[FactStatement]:
    sents = _gather_sentences(cluster)
    if not sents:
        return []
    vecs = embedder.encode([s.text for s in sents])
    groups = _group(sents, vecs)

    facts: list[FactStatement] = []
    for members in groups:
        sources: dict[str, _Sent] = {}
        for s in sorted((sents[i] for i in members), key=lambda s: (-s.weight, len(s.text))):
            sources.setdefault(s.source_name, s)
        support = list(sources.values())
        spans = [
            QuoteSpan(source_name=s.source_name, url=s.url, quote=s.text, bias=s.bias)
            for s in support[:5]
        ]
        diversity = min(len(support), 5) / 5
        conf = sum(s.weight for s in support) / len(support) * 0.5 + diversity * 0.5
        facts.append(
            FactStatement(
                text=support[0].text,
                quote_spans=spans,
                confidence=round(conf, 2),
                single_source_claim=len(support) == 1,
            )
        )

    facts.sort(key=lambda f: (not f.single_source_claim, f.confidence, len(f.quote_spans)), reverse=True)
    return facts[:max_facts]
