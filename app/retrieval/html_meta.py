from html.parser import HTMLParser
from urllib.parse import urljoin


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.images: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "meta":
            return
        values = {key.lower(): (value or "") for key, value in attrs if key}
        prop = (values.get("property") or values.get("name") or "").lower()
        if prop in {"og:image", "og:image:url", "twitter:image"} and values.get("content"):
            self.images.append(values["content"].strip())


def extract_image_url(html: str, base_url: str) -> str | None:
    parser = _MetaParser()
    parser.feed(html)
    parser.close()
    for candidate in parser.images:
        if candidate:
            return urljoin(base_url, candidate)
    return None
