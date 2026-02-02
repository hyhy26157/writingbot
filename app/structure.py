import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Optional


_WHITESPACE_RE = re.compile(r"[ \t\r\f\v]+")


def html_to_plain_text(html: str) -> str:
    parser = _PlainTextParser()
    parser.feed(html or "")
    text = parser.get_text()
    text = _WHITESPACE_RE.sub(" ", text)
    return text.strip()


def html_to_structure_json(html: str) -> dict[str, Any]:
    parser = _StructureParser()
    parser.feed(html or "")
    return {"version": 1, "blocks": parser.blocks}


@dataclass
class _Segment:
    text: str
    bold: bool
    italic: bool


class _PlainTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._last_was_space = True

    def handle_data(self, data: str) -> None:
        if not data:
            return
        if self._parts and not self._last_was_space:
            self._parts.append(" ")
        self._parts.append(data)
        self._last_was_space = False

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"br", "p", "div", "h1", "h2", "li", "blockquote"}:
            if self._parts and not self._last_was_space:
                self._parts.append(" ")
                self._last_was_space = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"p", "div", "h1", "h2", "li", "blockquote"}:
            if self._parts and not self._last_was_space:
                self._parts.append(" ")
                self._last_was_space = True

    def get_text(self) -> str:
        return "".join(self._parts)


class _StructureParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[dict[str, Any]] = []
        self._current_block: Optional[dict[str, Any]] = None
        self._segments: list[_Segment] = []
        self._bold = 0
        self._italic = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in {"strong", "b"}:
            self._bold += 1
        elif tag in {"em", "i"}:
            self._italic += 1

        if tag in {"h1", "h2", "p", "div", "blockquote", "li"}:
            self._start_block(tag)
        elif tag == "br":
            self._append_text("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"strong", "b"}:
            self._bold = max(0, self._bold - 1)
        elif tag in {"em", "i"}:
            self._italic = max(0, self._italic - 1)

        if tag in {"h1", "h2", "p", "div", "blockquote", "li"}:
            self._flush_block()

    def handle_data(self, data: str) -> None:
        self._append_text(data)

    def _start_block(self, tag: str) -> None:
        if self._current_block is None:
            self._current_block = _block_for_tag(tag)
            return
        # If we're already in a block, keep accumulating until it closes.

    def _append_text(self, data: str) -> None:
        if not data:
            return
        if self._current_block is None:
            if data.strip():
                self._current_block = _block_for_tag("p")
            else:
                return
        if not self._segments:
            self._segments.append(_Segment(text=data, bold=self._bold > 0, italic=self._italic > 0))
            return
        last = self._segments[-1]
        if last.bold == (self._bold > 0) and last.italic == (self._italic > 0):
            last.text += data
        else:
            self._segments.append(_Segment(text=data, bold=self._bold > 0, italic=self._italic > 0))

    def _flush_block(self) -> None:
        if self._current_block is None:
            self._segments = []
            return
        text = "".join(s.text for s in self._segments)
        if not text.strip():
            self._current_block = None
            self._segments = []
            return
        inlines = []
        for s in self._segments:
            t = s.text.replace("\n", " ")
            t = _WHITESPACE_RE.sub(" ", t)
            t = t.strip()
            if not t:
                continue
            inlines.append({"text": t, "marks": {"bold": s.bold, "italic": s.italic}})
        self._current_block["inlines"] = inlines
        self.blocks.append(self._current_block)
        self._current_block = None
        self._segments = []


def _block_for_tag(tag: str) -> dict[str, Any]:
    if tag == "h1":
        return {"type": "heading", "level": 1, "inlines": []}
    if tag == "h2":
        return {"type": "heading", "level": 2, "inlines": []}
    if tag == "blockquote":
        return {"type": "blockquote", "inlines": []}
    if tag == "li":
        return {"type": "list_item", "inlines": []}
    return {"type": "paragraph", "inlines": []}

