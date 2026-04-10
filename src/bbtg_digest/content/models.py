from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Image:
    url: str
    alt: str = ""
    caption: str = ""
    # バンドル書き出し時に決定される情報
    saved_filename: str = ""
    download_failed: bool = False


@dataclass
class Section:
    heading: str
    content: str
    images: list[Image] = field(default_factory=list)


@dataclass
class Article:
    title: str
    url: str
    published: str
    sections: list[Section] = field(default_factory=list)
    raw_html: str = ""
    source_dir: Path | None = None


@dataclass
class TranslatedSection:
    heading_ja: str
    content_ja: str
    images: list[Image] = field(default_factory=list)
    image_annotations: list[str] = field(default_factory=list)


@dataclass
class TranslatedArticle:
    title_ja: str
    original_url: str
    published: str
    sections: list[TranslatedSection] = field(default_factory=list)
    # Substack リーダー経由 HTML など、原文 URL に注記が必要な場合のテキスト
    source_url_notice: str = ""
    # 翻訳失敗などで Markdown 冒頭に出したい追加の注記
    translation_notices: list[str] = field(default_factory=list)
