"""Word (.docx) export of the monthly briefing, in the app's ledger-paper style.

Built with the standard library only (a .docx is a zip of XML parts), so no new package is needed.
The briefing arrives as Markdown from the AI analyst; this turns its headings, bullets, numbered
items and **bold** into real Word formatting, so no Markdown symbols reach the reader.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timezone
from xml.sax.saxutils import escape

# same palette as the Excel report (export.py), without the leading '#'
GREEN, INK, MUTED, LINE = "1E6B46", "14231C", "5E6B63", "D3DBD2"
FONT = "Calibri"

_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_LINK = re.compile(r"\[([^\]]+)\]\((?:[^)]*)\)")          # [text](url) -> text
_INLINE = re.compile(r"(\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|`[^`]+`)")


def _esc(s: str) -> str:
    return escape(_BAD_XML.sub("", s))


def _run(text: str, bold=False, italic=False, color=None, size=None) -> str:
    props = ""
    if bold:
        props += "<w:b/>"
    if italic:
        props += "<w:i/>"
    if color:
        props += f'<w:color w:val="{color}"/>'
    if size:
        props += f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{_esc(text)}</w:t></w:r>'


def _inline(text: str, bold=False) -> str:
    """Markdown inline formatting -> Word runs. Bracketed sources like [IRS, ...] stay as plain text."""
    text = _LINK.sub(r"\1", text)
    out = []
    for part in _INLINE.split(text):
        if not part:
            continue
        if (part.startswith("**") and part.endswith("**")) or (part.startswith("__") and part.endswith("__")):
            out.append(_run(part[2:-2], bold=True))
        elif part.startswith("`") and part.endswith("`"):
            out.append(_run(part[1:-1], bold=bold))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append(_run(part[1:-1], bold=bold, italic=True))
        else:
            out.append(_run(part.replace("**", ""), bold=bold))
    return "".join(out)


def _para(runs: str, style: str | None = None, ppr_extra: str = "") -> str:
    ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + ppr_extra
    return f"<w:p><w:pPr>{ppr}</w:pPr>{runs}</w:p>"


def _list_item(marker: str, text: str) -> str:
    # hanging indent with a tab after the marker, so wrapped lines align with the text
    ind = '<w:tabs><w:tab w:val="left" w:pos="360"/></w:tabs><w:ind w:left="360" w:hanging="360"/>'
    marker_run = _run(marker, bold=True, color=GREEN) + "<w:r><w:tab/></w:r>"
    return _para(marker_run + _inline(text), "ListItem", ind)


def _body(markdown: str) -> str:
    parts, para_lines = [], []

    def flush():
        if para_lines:
            parts.append(_para(_inline(" ".join(para_lines))))
            para_lines.clear()

    for raw in markdown.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            flush()
            continue
        if re.fullmatch(r"[-*_]{3,}", line):           # horizontal rule: just a paragraph break
            flush()
            continue
        m = re.match(r"(#{1,6})\s+(.*)", line)
        if m:
            flush()
            heading = re.sub(r"[*_`]", "", m.group(2)).strip()
            parts.append(_para(_run(heading), "Heading1" if len(m.group(1)) <= 3 else "Heading2"))
            continue
        m = re.match(r"[-*+•]\s+(.*)", line)
        if m:
            flush()
            parts.append(_list_item("•", m.group(1)))
            continue
        m = re.match(r"(\d+)[.)]\s+(.*)", line)
        if m:
            flush()
            parts.append(_list_item(f"{m.group(1)}.", m.group(2)))
            continue
        para_lines.append(line)
    flush()
    return "".join(parts)


_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')


def build_briefing_docx(markdown: str, month_label: str, business: str = "CashSight") -> bytes:
    """Return a .docx (bytes) for the briefing text. month_label e.g. 'February 2027'."""
    today = datetime.now().strftime("%B %d, %Y").replace(" 0", " ")
    head = (
        _para(_run("CashSight", bold=True, color=GREEN, size=40)
              + _run("  Monthly briefing", color=INK, size=40), "Title")
        + _para(_run(f"{month_label}  ·  prepared {today}", color=MUTED, size=20),
                ppr_extra='<w:pBdr><w:bottom w:val="single" w:sz="12" w:space="8" w:color="' + GREEN + '"/></w:pBdr>'
                          '<w:spacing w:after="240"/>')
        + _para(_run("All figures come from the books and the forecast. Future figures are estimates.",
                     italic=True, color=MUTED, size=18), ppr_extra='<w:spacing w:after="120"/>')
    )
    sect = ('<w:sectPr><w:footerReference w:type="default" r:id="rIdFooter"/>'
            '<w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1080" w:right="1260" w:bottom="1080" w:left="1260" w:header="540" w:footer="540" w:gutter="0"/>'
            '</w:sectPr>')
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:document {_NS}><w:body>{head}{_body(markdown)}{sect}</w:body></w:document>')

    footer = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr {_NS}>'
              + _para(_run(f"CashSight monthly briefing · {month_label}", color=MUTED, size=16)
                      + _run("    Page ", color=MUTED, size=16)
                      + '<w:fldSimple w:instr=" PAGE "><w:r><w:rPr><w:color w:val="' + MUTED
                      + '"/><w:sz w:val="16"/></w:rPr><w:t>1</w:t></w:r></w:fldSimple>',
                      ppr_extra='<w:pBdr><w:top w:val="single" w:sz="4" w:space="6" w:color="' + LINE + '"/></w:pBdr>')
              + "</w:ftr>")

    styles = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles {_NS}>
<w:docDefaults>
 <w:rPrDefault><w:rPr><w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" w:eastAsia="{FONT}" w:cs="{FONT}"/>
  <w:color w:val="{INK}"/><w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="en-US"/></w:rPr></w:rPrDefault>
 <w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault>
</w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:qFormat/>
 <w:pPr><w:spacing w:after="40"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
 <w:next w:val="Normal"/><w:qFormat/>
 <w:pPr><w:keepNext/><w:spacing w:before="280" w:after="100"/>
  <w:pBdr><w:bottom w:val="single" w:sz="4" w:space="3" w:color="{LINE}"/></w:pBdr><w:outlineLvl w:val="0"/></w:pPr>
 <w:rPr><w:b/><w:color w:val="{GREEN}"/><w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>
 <w:next w:val="Normal"/><w:qFormat/>
 <w:pPr><w:keepNext/><w:spacing w:before="200" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr>
 <w:rPr><w:b/><w:color w:val="{GREEN}"/><w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="ListItem"><w:name w:val="List Item"/><w:basedOn w:val="Normal"/>
 <w:pPr><w:spacing w:after="80"/></w:pPr></w:style>
</w:styles>'''

    created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<dc:title>{_esc(f"{business} monthly briefing - {month_label}")}</dc:title><dc:creator>CashSight</dc:creator>
<dcterms:created xsi:type="dcterms:W3CDTF">{created}</dcterms:created></cp:coreProperties>'''

    content_types = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>'''
    rels = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>'''
    doc_rels = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
<Relationship Id="rIdFooter" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>
</Relationships>'''

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", styles)
        z.writestr("word/footer1.xml", footer)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("docProps/core.xml", core)
    return buf.getvalue()
