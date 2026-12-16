"""Write the transcript as a Word file, without a Word library.

A .docx is a zip of XML. This writes the parts Word needs - the content types,
the package relationship, the document, one style - so `--docx` costs nothing
to install and does not drag a document library into a caption tool.

The document is a heading, then a table: the timecode in the first column and
the line in the second. With a translation it is three columns, the original
and the translation side by side, which is the shape a producer works in.

The zip is written with fixed timestamps, so the same transcript with the same
date produces the same bytes.
"""

from __future__ import annotations

import datetime
import zipfile
from typing import Iterable, List, Optional, Sequence

from .subtitles import Cue

__all__ = ["write_docx", "timecode", "timecode_range"]

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>
"""

_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>
"""

_DOCUMENT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>
"""

_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:rPr><w:sz w:val="24"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading">
    <w:name w:val="heading 1"/>
    <w:basedOn w:val="Normal"/>
    <w:pPr><w:spacing w:after="240"/><w:outlineLvl w:val="0"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="36"/></w:rPr>
  </w:style>
</w:styles>
"""

_BORDERS = (
    "<w:tblBorders>"
    + "".join(
        '<w:%s w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>' % edge
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    + "</w:tblBorders>"
)

_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
_MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


def timecode(seconds: float) -> str:
    """``HH:MM:SS.cc``, the centisecond form producers read."""
    centis = int(round(max(0.0, seconds) * 100))
    hours, rest = divmod(centis, 360000)
    minutes, rest = divmod(rest, 6000)
    secs, cs = divmod(rest, 100)
    return "%02d:%02d:%02d.%02d" % (hours, minutes, secs, cs)


def timecode_range(cue: Cue) -> str:
    return "%s - %s" % (timecode(cue.start), timecode(cue.end))


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _run(
    text: str,
    bold: bool = False,
    size: Optional[int] = None,
    right_to_left: Optional[bool] = None,
) -> str:
    properties = []
    if bold:
        properties.append("<w:b/>")
    if size:
        properties.append('<w:sz w:val="%d"/>' % size)
    if right_to_left is not None:
        properties.append('<w:rtl w:val="%d"/>' % (1 if right_to_left else 0))
    return '<w:r><w:rPr>%s</w:rPr><w:t xml:space="preserve">%s</w:t></w:r>' % (
        "".join(properties),
        _escape(text),
    )


def _paragraph(
    runs: Sequence[str],
    right_to_left: bool = False,
    style: Optional[str] = None,
    spacing_after: Optional[int] = None,
) -> str:
    properties = []
    if style:
        properties.append('<w:pStyle w:val="%s"/>' % style)
    if spacing_after is not None:
        properties.append('<w:spacing w:after="%d"/>' % spacing_after)
    properties.append("<w:bidi/>" if right_to_left else '<w:bidi w:val="0"/>')
    return "<w:p>%s%s</w:p>" % (
        "<w:pPr>%s</w:pPr>" % "".join(properties) if properties else "",
        "".join(runs),
    )


def _cell(
    runs: Sequence[str],
    width: int,
    right_to_left: bool = False,
    shade: Optional[str] = None,
) -> str:
    properties = ['<w:tcW w:w="%d" w:type="dxa"/>' % width]
    if shade:
        properties.append('<w:shd w:val="clear" w:color="auto" w:fill="%s"/>' % shade)
    return "<w:tc><w:tcPr>%s</w:tcPr>%s</w:tc>" % (
        "".join(properties),
        _paragraph(runs, right_to_left=right_to_left, spacing_after=60),
    )


def _table(
    rows: Sequence[Sequence[str]],
    widths: Sequence[int],
    rtl_cells: Sequence[Sequence[bool]],
    right_to_left: bool,
    header: bool = True,
) -> str:
    grid = "".join('<w:gridCol w:w="%d"/>' % width for width in widths)
    parts = [
        "<w:tbl><w:tblPr>",
        '<w:tblW w:w="0" w:type="auto"/>',
        _BORDERS,
        '<w:tblLayout w:type="fixed"/>',
        '<w:tblCellMar><w:left w:w="115" w:type="dxa"/><w:right w:w="115" w:type="dxa"/></w:tblCellMar>',
        "<w:bidiVisual/>" if right_to_left else "",
        "</w:tblPr><w:tblGrid>%s</w:tblGrid>" % grid,
    ]
    for index, row in enumerate(rows):
        is_header = header and index == 0
        row_properties = (
            "<w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>"
            if is_header
            else "<w:trPr><w:cantSplit/></w:trPr>"
        )
        cells = "".join(
            _cell(
                [
                    _run(
                        value,
                        bold=is_header,
                        size=None if position else 20,
                        right_to_left=rtl_cells[index][position],
                    )
                ],
                widths[position],
                right_to_left=rtl_cells[index][position],
                shade="F2F2F2" if is_header else None,
            )
            for position, value in enumerate(row)
        )
        parts.append("<w:tr>%s%s</w:tr>" % (row_properties, cells))
    parts.append("</w:tbl>")
    return "".join(parts)


def _document(
    cues: Sequence[Cue],
    title: str,
    language: str,
    target_language: str,
    translations: Optional[Sequence[Sequence[str]]],
    date: str,
    right_to_left: bool,
) -> str:
    body: List[str] = []
    if title:
        body.append(_paragraph([_run(title, bold=True)], right_to_left=right_to_left, style="Heading"))
    summary = " · ".join(part for part in (language, "%d cues" % len(cues), date) if part)
    if summary:
        body.append(_paragraph([_run(summary)], right_to_left=right_to_left, spacing_after=240))

    has_translation = translations is not None
    widths = [3400, 3150, 3150] if has_translation else [3700, 6000]
    header = ["Timecode", language or "Text"]
    if has_translation:
        header.append(target_language or "Translation")
    from .scripts import caption_script, is_rtl_script

    rows: List[Sequence[str]] = [header]
    rtl_cells: List[Sequence[bool]] = [[False] * len(widths)]
    for index, cue in enumerate(cues):
        # a document reads as sentences; the caption's own line breaks belong
        # to the frame, not to the table
        cells = [timecode_range(cue), " ".join(cue.lines)]
        if has_translation:
            lines = translations[index]
            cells.append(" ".join(lines) if not isinstance(lines, str) else lines)
        rows.append(cells)
        # each cell follows its own script: an English translation beside an
        # Arabic original must not inherit the Arabic direction, or the full
        # stop lands at the start of the line
        rtl_cells.append(
            [False] + [is_rtl_script(caption_script(cell)) for cell in cells[1:]]
        )
    body.append(_table(rows, widths, rtl_cells, right_to_left))

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>%s<w:sectPr/></w:body></w:document>\n" % "".join(body)
    )


def write_docx(
    cues: Iterable[Cue],
    path: str,
    title: str = "",
    language: str = "",
    target_language: str = "",
    translations: Optional[Sequence[Sequence[str]]] = None,
    date: Optional[str] = None,
    right_to_left: bool = False,
) -> str:
    """Write a heading, then a table: timecode, line, and the translation.

    ``translations`` is one entry per cue, each a list of lines, and adds the
    third column. ``date`` is the string that goes under the heading; it
    defaults to today.
    """
    cues = list(cues)
    if translations is not None and len(translations) != len(cues):
        raise ValueError(
            "one translation per cue: %d cues, %d translations"
            % (len(cues), len(translations))
        )
    if date is None:
        today = datetime.date.today()
        date = "%d %s %d" % (today.day, _MONTHS[today.month - 1], today.year)

    parts = {
        "[Content_Types].xml": _CONTENT_TYPES,
        "_rels/.rels": _RELS,
        "word/_rels/document.xml.rels": _DOCUMENT_RELS,
        "word/styles.xml": _STYLES,
        "word/document.xml": _document(
            cues, title, language, target_language, translations, date, right_to_left
        ),
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            info = zipfile.ZipInfo(name, date_time=_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o600 << 16
            archive.writestr(info, text.encode("utf-8"))
    return path
