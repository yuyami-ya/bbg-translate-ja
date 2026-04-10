import logging
import re

from bs4 import BeautifulSoup, Tag

from bbtg_digest.content.models import Article, Image, Section

logger = logging.getLogger(__name__)

# 本文コンテナ候補のセレクタ順序。Substack 実サンプル (tmp/paid-sample-spotify.html)
# の解析結果から、div.body が最短で本文に到達するため先頭に置く。
BODY_CANDIDATE_SELECTORS: tuple[str, ...] = (
    "div.body",
    "article",
    "div.available-content",
    "div.post-content",
)

# 本文抽出前に削除する要素。スクリプト・スタイル・外部埋め込みなどノイズを除去する。
NOISE_TAGS: tuple[str, ...] = ("script", "style", "iframe", "noscript", "svg")

# <title> 先頭に付く未読通知数プレフィックス "(N) " を剥がすためのパターン。
TITLE_UNREAD_PREFIX = re.compile(r"^\(\d+\)\s*")


def extract_article(title: str, url: str, published: str, html: str) -> Article:
    """HTML から Article を抽出する"""
    soup = BeautifulSoup(html, "lxml")
    sections = _split_sections(soup)

    return Article(
        title=title,
        url=url,
        published=published,
        sections=sections,
        raw_html=html,
    )


def isolate_article_body(html: str) -> str:
    """入力 HTML から本文のコンテナ要素だけを切り出して返す

    候補順に探索し、最初にヒットした要素の HTML 文字列を返す。いずれも見つからない
    場合は入力 HTML 全体をフォールバックとして返す。候補内の script / style /
    iframe / noscript / svg タグは事前に decompose() で除去する。

    Args:
        html: 入力 HTML (ファイル or stdin or urllib で取得したもの)。

    Returns:
        本文コンテナの HTML 文字列。
    """
    soup = BeautifulSoup(html, "lxml")

    for selector in BODY_CANDIDATE_SELECTORS:
        element = soup.select_one(selector)
        if element is not None:
            _strip_noise(element)
            logger.debug("本文コンテナを検出: %s", selector)
            return str(element)

    logger.warning("本文コンテナが見つからないため入力 HTML 全体を本文として扱う")
    _strip_noise(soup)
    return str(soup)


def extract_html_metadata(html: str) -> dict[str, str | None]:
    """HTML からタイトル / 公開日 / 原文 URL のメタ情報を抽出する

    戻り値の各要素は、抽出できなかった場合 None となる。CLI 側は未指定時のみ
    この値を使い、ユーザー引数が渡されていればそちらで上書きする想定である。

    - title: og:title を優先し、無ければ <title> を使う。<title> の場合は
      ブラウザ未読通知数の "(N) " プレフィックスを strip する。
    - published_at: meta[property="article:published_time"] の content を返す。
      ロケール依存テキスト (例: "4月 09, 2026") はパースが不確実なので採用しない。
    - source_url: link[rel="canonical"] を優先し、無ければ og:url を使う。
      Substack リーダー経由の HTML では substack.com/home/post/p-xxx 形式となり、
      元の blog.bytebytego.com URL を取得するのは不可能である点に注意。

    Args:
        html: 入力 HTML。

    Returns:
        {"title": str | None, "published_at": str | None, "source_url": str | None}
    """
    soup = BeautifulSoup(html, "lxml")

    return {
        "title": _extract_title(soup),
        "published_at": _extract_published_at(soup),
        "source_url": _extract_source_url(soup),
    }


def _strip_noise(scope) -> None:
    """scope 以下の NOISE_TAGS を除去する (破壊的)"""
    for tag in scope.find_all(list(NOISE_TAGS)):
        tag.decompose()


def _get_meta_content(soup: BeautifulSoup, property_name: str) -> str | None:
    tag = soup.find("meta", attrs={"property": property_name})
    if tag is None:
        return None
    content = tag.get("content")
    if not content:
        return None
    stripped = content.strip()
    return stripped or None


def _extract_title(soup: BeautifulSoup) -> str | None:
    og_title = _get_meta_content(soup, "og:title")
    if og_title:
        return og_title

    title_tag = soup.find("title")
    if title_tag is None:
        return None
    text = title_tag.get_text(strip=True)
    if not text:
        return None
    return TITLE_UNREAD_PREFIX.sub("", text) or None


def _extract_published_at(soup: BeautifulSoup) -> str | None:
    return _get_meta_content(soup, "article:published_time")


def _extract_source_url(soup: BeautifulSoup) -> str | None:
    canonical = soup.find("link", rel="canonical")
    if canonical is not None:
        href = canonical.get("href")
        if href and href.strip():
            return href.strip()
    return _get_meta_content(soup, "og:url")


def _split_sections(soup: BeautifulSoup) -> list[Section]:
    """HTML を h2/h3 ベースでセクション分割する"""
    headings = soup.find_all(["h2", "h3"])

    if not headings:
        # 見出しがない場合は全体を1セクションとして扱う
        text = _extract_text(soup)
        images = _extract_images(soup)
        return [Section(heading="", content=text, images=images)]

    sections = []

    # 最初の見出しより前のコンテンツ（イントロ）
    first_heading = headings[0]
    intro_elements = []
    for sibling in first_heading.previous_siblings:
        if isinstance(sibling, Tag):
            intro_elements.append(sibling)
    if intro_elements:
        intro_elements.reverse()
        intro_soup = BeautifulSoup("".join(str(el) for el in intro_elements), "lxml")
        intro_text = _extract_text(intro_soup)
        intro_images = _extract_images(intro_soup)
        if intro_text.strip():
            sections.append(Section(heading="", content=intro_text, images=intro_images))

    # 各見出しとその後のコンテンツ
    for i, heading in enumerate(headings):
        heading_text = heading.get_text(strip=True)

        # この見出しから次の見出しまでの要素を収集
        content_elements = []
        sibling = heading.next_sibling
        next_heading = headings[i + 1] if i + 1 < len(headings) else None

        while sibling:
            if sibling == next_heading:
                break
            if isinstance(sibling, Tag):
                content_elements.append(sibling)
            sibling = sibling.next_sibling

        section_html = "".join(str(el) for el in content_elements)
        section_soup = BeautifulSoup(section_html, "lxml")

        # Sponsored セクションを除外する
        if "(Sponsored)" in heading_text or "(sponsored)" in heading_text:
            logger.debug("Sponsored セクションをスキップ: %s", heading_text)
            continue

        text = _extract_text(section_soup)
        images = _extract_images(section_soup)
        sections.append(Section(heading=heading_text, content=text, images=images))

    return sections


def _extract_text(soup: BeautifulSoup) -> str:
    """HTML からテキストを抽出する (段落区切りを維持)

    ``<p>``, ``<li>``, ``<pre>``, ``<blockquote>`` を段落要素として扱う。
    ``<li>`` や ``<blockquote>`` が内部に ``<p>`` を含む場合、``find_all``
    では両方ヒットしてしまうため、祖先にブロック要素が存在する要素を skip
    して重複抽出を防ぐ。Substack の実記事は ``<ul><li><p>...</p></li></ul>``
    の構造を多用するのでこの保護が効く。
    """
    paragraphs: list[str] = []
    block_ancestors = ("li", "blockquote", "pre")
    for element in soup.find_all(["p", "li", "pre", "blockquote"]):
        if element.find_parent(block_ancestors):
            continue
        text = element.get_text(strip=True)
        if text:
            paragraphs.append(text)
    return "\n\n".join(paragraphs)


def _extract_images(soup: BeautifulSoup) -> list[Image]:
    """HTML から画像を抽出する"""
    images = []
    for img in soup.find_all("img"):
        url = img.get("src", "")
        if not url:
            continue
        # トラッキングピクセルや小さいアイコンを除外
        if "tracking" in url.lower() or "pixel" in url.lower():
            continue

        alt = img.get("alt", "")

        # figcaption があればキャプションとして取得
        caption = ""
        parent = img.parent
        if parent and parent.name == "figure":
            figcaption = parent.find("figcaption")
            if figcaption:
                caption = figcaption.get_text(strip=True)

        images.append(Image(url=url, alt=alt, caption=caption))

    return images
