from datetime import date
from pathlib import Path

from analysisdaily.config import Settings
from analysisdaily.delivery.notion import _block, md_to_children
from analysisdaily.ingestion.fixture import load_fixture_dir
from analysisdaily.orchestration.pipeline import run_pipeline

FIXTURE = Path(__file__).resolve().parents[1] / "data" / "e2e_sample"


def test_end_to_end_pipeline(tmp_path):
    settings = Settings(embedding_backend="tfidf", app_data_dir=tmp_path)
    arts = load_fixture_dir(FIXTURE)
    reports, daily = run_pipeline(arts, settings, report_date=date(2026, 9, 2), out_dir=tmp_path / "reports")
    assert reports, "应产出至少一条日报"
    for r in reports:
        assert r.verified_facts, "每条日报必须有核验事实"
        assert "!" not in r.headline, "headline 禁止感叹号"
        assert (tmp_path / "reports" / f"{r.event_id}.json").exists()
        assert (tmp_path / "reports" / f"{r.event_id}.md").exists()
    assert daily.source_total == len({s.name for r in reports for s in r.sources})
    out = tmp_path / "reports"
    en = (out / "daily-2026-09-02.en.md").read_text(encoding="utf-8")
    zh = (out / "daily-2026-09-02.zh.md").read_text(encoding="utf-8")
    assert "## Top stories" in en and "## 今日要点" in zh
    assert "部分条目保留英文原文。" in zh
    assert en.count("\n### ") == daily.shown_count
    assert len(md_to_children(zh)) < 100
    blocks = [_block(kind, value) for kind, value in md_to_children(zh)]
    urls = {
        run["text"]["link"]["url"]
        for block in blocks
        for run in block[block["type"]]["rich_text"]
        if "link" in run["text"]
    }
    assert urls
    assert urls <= {a.url for a in arts}
