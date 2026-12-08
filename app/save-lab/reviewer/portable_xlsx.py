"""Small standard-library XLSX exporter for portable installs, no Node dependency."""
import io
import math
import re
import zipfile
from xml.sax.saxutils import escape


def column(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26); s = chr(65 + r) + s
    return s


def text(v):
    return escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(v))[:32767])


def export(payload):
    out = io.BytesIO()
    sheets = payload['tables']; ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        types = ['<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>', '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
        names = []; links = []
        for i, sheet in enumerate(sheets, 1):
            name = re.sub(r'[\\/*?:\[\]]', '_', sheet['name'])[:31]
            names.append(f'<sheet name="{text(name)}" sheetId="{i}" r:id="rId{i}"/>')
            links.append(f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>')
            types.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
            rows = []
            headers = sheet['headers']
            for ri, values in enumerate([headers] + sheet['rows'], 1):
                cells = []
                for ci, value in enumerate(values, 1):
                    ref = f'{column(ci)}{ri}'
                    style = 1 if ri == 1 else 2 if isinstance(value, (float, int)) and not isinstance(value, bool) and '率' in str(headers[ci - 1]) else 0
                    if value is None: continue
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                        # Long IDs must remain text, preserving all digits.
                        body = f'<v>{value}</v>' if abs(value) < 10**15 else f'<is><t>{value}</t></is>'
                        kind = '' if abs(value) < 10**15 else ' t="inlineStr"'
                    else: body = f'<is><t xml:space="preserve">{text(value)}</t></is>'; kind = ' t="inlineStr"'
                    cells.append(f'<c r="{ref}" s="{style}"{kind}>{body}</c>')
                rows.append(f'<row r="{ri}">' + ''.join(cells) + '</row>')
            widths = ''.join(f'<col min="{j}" max="{j}" width="{44 if any(w in h for w in ("武器", "遗物", "词条")) else 20}" customWidth="1"/>' for j, h in enumerate(headers, 1))
            xml = f'<worksheet xmlns="{ns}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" state="frozen"/></sheetView></sheetViews><cols>{widths}</cols><sheetData>{"".join(rows)}</sheetData><autoFilter ref="A1:{column(len(headers))}{len(rows)}"/></worksheet>'
            z.writestr(f'xl/worksheets/sheet{i}.xml', xml)
        links.append(f'<Relationship Id="styles" Type="{rel}/styles" Target="styles.xml"/>')
        z.writestr('xl/workbook.xml', f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>{"".join(names)}</sheets><calcPr calcMode="autoNoTable" iterate="1" iterateCount="100" iterateDelta="0.001"/></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + ''.join(links) + '</Relationships>')
        z.writestr('_rels/.rels', f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>' + ''.join(types) + '</Types>')
        z.writestr('xl/styles.xml', f'<styleSheet xmlns="{ns}"><fonts count="2"><font><sz val="11"/><name val="Microsoft YaHei"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF243D52"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="3"><xf fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf><xf fontId="1" fillId="2" borderId="0" xfId="0" applyAlignment="1"><alignment wrapText="1"/></xf><xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    return out.getvalue()
