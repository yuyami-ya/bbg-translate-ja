import logging
import re
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class FeedEntry:
    """RSS フィードのエントリ"""

    title: str
    url: str
    published: str
    content_html: str
    is_paid: bool = False


def parse_entries(feed: "feedparser.FeedParserDict", count: int | None = None) -> list[FeedEntry]:
    """フィードからエントリ一覧を抽出する"""
    entries = []
    for entry in feed.entries:
        if count is not None and len(entries) >= count:
            break

        content_html = ""
        if hasattr(entry, "content") and entry.content:
            content_html = entry.content[0].get("value", "")
        elif hasattr(entry, "summary"):
            content_html = entry.summary

        is_paid = _is_paid_article(content_html)
        if is_paid:
            logger.info("有料記事をスキップ: %s", entry.title)
            continue

        published = ""
        if hasattr(entry, "published"):
            published = entry.published

        entries.append(FeedEntry(
            title=entry.get("title", ""),
            url=entry.get("link", ""),
            published=published,
            content_html=content_html,
            is_paid=is_paid,
        ))

    return entries


def _is_paid_article(html: str) -> bool:
    """有料記事かどうかを判定する"""
    if not html:
        return False
    if "paywall-title" in html:
        return True
    # 末尾が "Read more" リンクで終わるパターン（部分公開記事を含む）
    if re.search(r"Read more\s*</a>\s*(</p>\s*)?$", html.strip()):
        return True
    return False
