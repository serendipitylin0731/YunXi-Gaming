from urllib.parse import urlsplit

from markdown_it import MarkdownIt
from markupsafe import Markup


class AnnouncementParser(MarkdownIt):
    def validateLink(self, url: str) -> bool:
        # markdown-it passes normalized, entity-decoded destinations here.
        try:
            return urlsplit(url).scheme in ("", "http", "https", "mailto")
        except ValueError:
            return False


_parser = AnnouncementParser("commonmark", {"html": False, "breaks": True}).enable(
    ["table", "strikethrough"]
)


def announcement_markdown(source: str) -> Markup:
    return Markup(_parser.render(source))
