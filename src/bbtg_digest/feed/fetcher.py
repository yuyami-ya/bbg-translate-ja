import logging

import feedparser

logger = logging.getLogger(__name__)


class FeedFetchError(Exception):
    """フィード取得エラー"""

    pass


def fetch_feed(url: str, timeout: int = 30) -> feedparser.FeedParserDict:
    """RSS フィードを取得してパース結果を返す"""
    logger.info("フィード取得開始: %s", url)
    feed = feedparser.parse(url, request_headers={"User-Agent": "bbtg-digest/1.0"})
    if feed.bozo and not feed.entries:
        raise FeedFetchError(f"フィード取得に失敗: {feed.bozo_exception}")
    logger.info("フィード取得完了: %d 件", len(feed.entries))
    return feed
