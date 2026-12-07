"""只代理当前目录引用的 HTTPS 图片；浏览器仅得到本地不透明图片地址。"""
import hashlib
from pathlib import Path
import re
import threading
from urllib.parse import urlsplit
from urllib.request import build_opener, Request, ProxyHandler

MAX_IMAGE = 6 * 1024 * 1024


class MediaProxy:
    def __init__(self, cache, url_check, redirect_factory):
        self.cache = Path(cache) / 'images'
        self.cache.mkdir(parents=True, exist_ok=True)
        self.url_check = url_check
        self.redirect_factory = redirect_factory
        self.urls = {}
        self.lock = threading.Lock()
        self.limit = threading.BoundedSemaphore(6)

    def reference(self, value):
        if not isinstance(value, str) or not value.startswith('https://'):
            return value
        parsed = urlsplit(value)
        if not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
            return ''
        digest = hashlib.sha256(value.encode()).hexdigest()
        with self.lock:
            self.urls[digest] = value
        return 'images/' + digest

    def project(self, data):
        for post in data.get('posts', []):
            if post.get('cover'):
                post['cover'] = self.reference(post['cover'])
            body = post.get('body', '')
            body = re.sub(r'(!\[[^\]]*\]\()(https://[^\s)]+)', lambda m: m[1]+self.reference(m[2]), body)
            body = re.sub(r'(<img\b[^>]*\bsrc=["\x27])(https://[^"\x27]+)', lambda m: m[1]+self.reference(m[2]), body, flags=re.I)
            post['body'] = body
        for card in data.get('support', {}).get('cards', []):
            if card.get('image'):
                card['image'] = self.reference(card['image'])
        return data

    @staticmethod
    def image_type(raw):
        if raw.startswith(b'\x89PNG\r\n\x1a\n'):
            return 'image/png'
        if raw.startswith(b'\xff\xd8\xff'):
            return 'image/jpeg'
        if raw.startswith((b'GIF87a', b'GIF89a')):
            return 'image/gif'
        if raw.startswith(b'RIFF') and raw[8:12] == b'WEBP':
            return 'image/webp'
        if len(raw)>12 and raw[4:8] == b'ftyp' and raw[8:12] in (b'avif', b'avis'):
            return 'image/avif'
        raise ValueError('图片响应不是支持的静态图片格式')

    def get(self, digest):
        if not re.fullmatch('[a-f0-9]{64}', digest):
            raise KeyError('invalid image id')
        with self.lock:
            url = self.urls.get(digest)
        if not url:
            raise KeyError('unregistered image')
        path = self.cache / digest
        if path.is_file():
            raw = path.read_bytes()
            return raw, self.image_type(raw)
        if not self.limit.acquire(timeout=1):
            raise OSError('image queue busy')
        try:
            # 仅允许目录维护者已登记的图源域名，每次请求和跳转检查公网解析。
            hosts = [urlsplit(url).hostname]
            self.url_check(url, hosts)
            client = build_opener(ProxyHandler({}), self.redirect_factory(hosts))
            request = Request(url, headers={'User-Agent': 'GuangyaResources/1.1', 'Accept': 'image/avif,image/webp,image/png,image/jpeg,image/gif', 'Accept-Encoding': 'identity'})
            with client.open(request, timeout=10) as response:
                raw = response.read(MAX_IMAGE+1)
            if len(raw)>MAX_IMAGE:
                raise ValueError('图片超过 6 MiB')
            mime = self.image_type(raw)
            # 缓存以 URL 哈希命名，不向访客转发重定向或来源 HTTP 响应头。
            temp = self.cache / (digest+'.part')
            with self.lock:
                temp.write_bytes(raw)
                temp.replace(path)
            return raw, mime
        finally:
            self.limit.release()
