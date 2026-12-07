"""公开微云笔记的目录载荷解析：仅解析公开 JSON，不运行远端脚本。"""
import base64
import gzip
from html.parser import HTMLParser
import io
import json
import re

BEGIN = 'GUANGYA_CATALOG_GZIP_V1_BEGIN'
END = 'GUANGYA_CATALOG_GZIP_V1_END'


class NoteText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.output = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden += 1
        if tag in ('p', 'div', 'br', 'pre', 'li'):
            self.output.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.hidden = max(0, self.hidden-1)
        if tag in ('p', 'div', 'pre', 'li'):
            self.output.append('\n')

    def handle_data(self, text):
        if not self.hidden:
            self.output.append(text)


def unpack_note_page(raw, max_bytes):
    text = raw.decode('utf-8-sig')
    match = re.search(r'window\.syncData\s*=\s*', text)
    if not match:
        raise ValueError('微云分享页没有公开笔记正文')
    payload, _ = json.JSONDecoder().raw_decode(text[match.end():])
    notes = payload.get('shareInfo', {}).get('note_list', [])
    for note in notes:
        parser = NoteText()
        parser.feed(note.get('html_content', ''))
        plain = ''.join(parser.output)
        if BEGIN not in plain or END not in plain:
            continue
        encoded = re.sub(r'\s+', '', plain.split(BEGIN, 1)[1].split(END, 1)[0])
        packed = base64.b64decode(encoded, validate=True)
        with gzip.GzipFile(fileobj=io.BytesIO(packed)) as stream:
            decoded = stream.read(max_bytes+1)
        if len(decoded) > max_bytes:
            raise ValueError('微云目录解压后超出大小限制')
        return json.loads(decoded.decode('utf-8-sig'))
    raise ValueError('微云笔记中没有光鸭资源目录载荷')


def make_note(catalog):
    raw = json.dumps(catalog, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    encoded = base64.b64encode(gzip.compress(raw, mtime=0)).decode()
    lines = '\n'.join(encoded[i:i+120] for i in range(0, len(encoded), 120))
    counts = '\n'.join(f"{cat['name']}：{sum(p['category']==cat['id'] for p in catalog['posts'])} 条" for cat in catalog['categories'])
    return f"光鸭资源\n\n备用资源目录，应用自动读取。请保留下面的开始与结束标记。\n\n{counts}\n\n{BEGIN}\n{lines}\n{END}\n"
