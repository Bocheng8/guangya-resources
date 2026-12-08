"""光鸭资源：只读静态服务 + 匿名远程目录同步，无数据库、无访客账号。"""
from __future__ import annotations

import argparse
import copy
import errno
import hashlib
import ipaddress
import json
import logging
import mimetypes
import math
import os
from pathlib import Path
import socket
import socketserver
import stat
import signal
import tempfile
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from catalog_io import unpack_note_page
from media_proxy import MediaProxy

LOG = logging.getLogger("guangya")
MAX_BYTES = 8 * 1024 * 1024
GATEWAY_PREFIX = '/app/gyresource'


def validate_catalog(data):
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("目录必须是 version 为 1 的 JSON 对象")
    categories, posts = data.get("categories"), data.get("posts")
    if not isinstance(categories, list) or not 1 <= len(categories) <= 20:
        raise ValueError("categories 应包含 1～20 个分类")
    if not isinstance(posts, list) or len(posts) > 5000:
        raise ValueError("posts 应为数组，最多 5000 条")
    ids = set()
    children_by_category = {}
    for item in categories:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not isinstance(item.get("name"), str):
            raise ValueError("分类缺少 id 或 name")
        if not item["id"] or item["id"] in ids or len(item["id"]) > 80:
            raise ValueError("分类 id 为空、重复或过长")
        ids.add(item["id"])
        children = item.get('children', [])
        if not isinstance(children, list) or len(children) > 40:
            raise ValueError('分类 children 应为数组，最多 40 项')
        child_ids = set()
        for child in children:
            if not isinstance(child, dict) or not isinstance(child.get('id'), str) or not isinstance(child.get('name'), str):
                raise ValueError('子分类缺少 id 或 name')
            if not child['id'] or len(child['id']) > 80 or child['id'] in child_ids:
                raise ValueError('子分类 id 为空、重复或过长')
            child_ids.add(child['id'])
        children_by_category[item['id']] = child_ids
        for field in ("description", "icon"):
            if field in item and not isinstance(item[field], str):
                raise ValueError(f"分类 {field} 必须是文本")
    post_ids = set()
    for post in posts:
        if not isinstance(post, dict):
            raise ValueError("帖子必须是对象")
        for field in ("id", "title", "summary", "body", "category", "date"):
            if not isinstance(post.get(field), str):
                raise ValueError(f"帖子缺少文本字段 {field}")
        if not post["id"] or post["id"] in post_ids or len(post["id"]) > 120:
            raise ValueError("帖子 id 为空、重复或过长")
        post_ids.add(post["id"])
        if post["category"] not in ids:
            raise ValueError(f"帖子 {post['id']} 使用了不存在的分类")
        if 'subcategory' in post and (not isinstance(post['subcategory'], str) or post['subcategory'] not in children_by_category[post['category']]):
            raise ValueError('帖子使用了不存在的子分类')
        if len(post["body"]) > 100000 or len(post["title"]) > 300 or len(post["summary"]) > 2000:
            raise ValueError("帖子文本过长")
        try:
            datetime.strptime(post["date"], "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("帖子日期应为 YYYY-MM-DD") from exc
        tags = post.get("tags", [])
        if not isinstance(tags, list) or len(tags) > 30 or not all(isinstance(t, str) for t in tags):
            raise ValueError("tags 应为文本数组")
        if not isinstance(post.get("heat", 0), (int, float)) or isinstance(post.get("heat", 0), bool):
            raise ValueError("heat 应为数值")
        if not math.isfinite(post.get('heat', 0)):
            raise ValueError('heat 应为有限数值')
        for field in ("cover", "art", "format"):
            if field in post and not isinstance(post[field], str):
                raise ValueError(f"{field} 应为文本")
    updates = data.get('updates')
    if updates is not None:
        if not isinstance(updates, dict) or not isinstance(updates.get('batches'), list) or len(updates['batches']) > 5000:
            raise ValueError('updates.batches 应为批次数组')
        batch_ids = set()
        for batch in updates['batches']:
            if (not isinstance(batch, dict) or not isinstance(batch.get('id'), str)
                    or not batch['id'] or len(batch['id']) > 100 or batch['id'] in batch_ids
                    or batch.get('kind') not in ('baseline', 'addition')
                    or not isinstance(batch.get('createdAt'), str)
                    or not isinstance(batch.get('postIds'), list) or len(batch['postIds']) > 10000
                    or not all(isinstance(x, str) and 0 < len(x) <= 120 for x in batch['postIds'])
                    or len(set(batch['postIds'])) != len(batch['postIds'])):
                raise ValueError('更新批次格式不正确')
            batch_ids.add(batch['id'])
        latest = updates.get('latestBatchId')
        if latest is not None and (not isinstance(latest, str) or latest not in batch_ids):
            raise ValueError('最近更新批次不存在')
    if "site" in data:
        if not isinstance(data["site"], dict) or not all(isinstance(v, str) for v in data["site"].values()):
            raise ValueError("site 必须由文本字段组成")
    support = data.get("support", {})
    if not isinstance(support, dict):
        raise ValueError("support 应为对象")
    for field in ("message", "about"):
        if field in support and not isinstance(support[field], str):
            raise ValueError(f"support.{field} 应为文本")
    cards = support.get("cards", [])
    if not isinstance(cards, list) or len(cards) > 6:
        raise ValueError("support.cards 最多 6 项")
    for card in cards:
        if not isinstance(card, dict) or not all(isinstance(card.get(f, ""), str) for f in ("title", "description", "image")):
            raise ValueError("赞赏卡片字段应为文本")
    return data


def read_json(path, validate=False):
    with Path(path).open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("文件超过 8 MiB")
    data = json.loads(raw.decode("utf-8-sig"), parse_constant=lambda _: (_ for _ in ()).throw(ValueError("非法数值")))
    return validate_catalog(data) if validate else data


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            name = handle.name
            json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def check_remote_url(url, allowed_hosts):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("数据源必须使用不带用户名密码的 HTTPS 地址（443 端口）")
    host = (parsed.hostname or "").lower()
    if host not in allowed_hosts:
        raise ValueError(f"未允许的数据源域名：{host}，请由维护者加入 allowed_hosts")
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(addr[4][0]).is_global for addr in addresses):
        raise ValueError("数据源必须解析为公网地址")


class SafeRedirect(HTTPRedirectHandler):
    def __init__(self, allowed_hosts):
        super().__init__()
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_remote_url(newurl, self.allowed_hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_remote(url, allowed_hosts):
    check_remote_url(url, allowed_hosts)
    # 不继承系统代理或任何 NAS/云账号凭据；每次重定向也检查域名。
    opener = build_opener(ProxyHandler({}), SafeRedirect(allowed_hosts))
    req = Request(url, headers={"User-Agent": "GuangyaResources/1.0", "Accept": "application/json,text/plain;q=0.9", "Accept-Encoding": "identity"})
    with opener.open(req, timeout=15) as response:
        is_html = response.headers.get_content_type() == "text/html"
        if is_html and urlsplit(url).hostname != 'share.weiyun.com':
            raise ValueError("源地址返回网页，请提供文件正文直链，而不是网盘分享落地页")
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("远程目录超过 8 MiB")
    if is_html:
        return validate_catalog(unpack_note_page(raw, MAX_BYTES))
    try:
        data = json.loads(raw.decode("utf-8-sig"), parse_constant=lambda _: (_ for _ in ()).throw(ValueError("非法数值")))
    except (ValueError, UnicodeError) as exc:
        raise ValueError("源地址未返回有效 UTF-8 JSON 目录") from exc
    return validate_catalog(data)


class CatalogStore:
    def __init__(self, web, data, cache, fetcher=fetch_remote):
        self.web, self.data, self.cache = Path(web), Path(data), Path(cache)
        self.fetcher = fetcher
        self.lock = threading.Lock()
        self.wakeup = threading.Event()
        self.data.mkdir(parents=True, exist_ok=True)
        self.cache.mkdir(parents=True, exist_ok=True)
        (self.data / "media").mkdir(exist_ok=True)
        for name in ("content.json", "source.json"):
            target = self.data / name
            if not target.exists():
                # 原子写入；升级和再次启动不会覆盖维护者内容。
                atomic_json(target, read_json(self.web / name))
        self.current = read_json(self.data / "content.json", validate=True)
        self.current_meta = {"mode": "local", "stale": False}
        self.current_source = ""
        self.closed = threading.Event()

    def settings(self):
        cfg = read_json(self.data / "source.json")
        if not isinstance(cfg, dict) or not isinstance(cfg.get("url", ""), str):
            raise ValueError("source.json 的 url 必须是文本")
        allowed = cfg.get("allowed_hosts", ["raw.githubusercontent.com"])
        if not isinstance(allowed, list) or not all(isinstance(h, str) for h in allowed):
            raise ValueError("allowed_hosts 必须是域名数组")
        interval = int(cfg.get("refresh_seconds", 900))
        return cfg.get("url", "").strip(), [h.lower() for h in allowed], max(300, min(86400, interval))

    def fallback_urls(self):
        cfg = read_json(self.data / 'source.json')
        values = cfg.get('fallback_urls', [])
        if not isinstance(values, list) or len(values)>4 or not all(isinstance(url, str) for url in values):
            raise ValueError('fallback_urls 必须是最多 4 项的文本数组')
        return [url.strip() for url in values if url.strip()]

    def cache_path(self, url):
        return self.cache / ("catalog-" + hashlib.sha256(url.encode()).hexdigest()[:24] + ".json")

    def _set(self, data, meta, source=""):
        with self.lock:
            self.current, self.current_meta, self.current_source = data, meta, source

    def sync_once(self):
        url, allowed, interval = self.settings()
        if not url:
            local = read_json(self.data / "content.json", validate=True)
            self._set(local, {"mode": "local", "stale": False})
            return interval
        with self.lock:
            same_source = self.current_source == url
        if not same_source:
            # 在请求网络前恢复该源的缓存，首次打开无需等网络超时。
            try:
                saved = read_json(self.cache_path(url))
                self._set(validate_catalog(saved["catalog"]), {"mode": "remote", "stale": True, "updatedAt": saved["updatedAt"]}, url)
            except (OSError, ValueError, KeyError, TypeError):
                self._set(read_json(self.data / "content.json", validate=True), {"mode": "remote", "stale": True}, url)
        try:
            remote = None
            failures = []
            used_backup = False
            for index, candidate in enumerate([url]+self.fallback_urls()):
                try:
                    remote = self.fetcher(candidate, allowed)
                    validate_catalog(remote)
                    used_backup = index>0
                    break
                except Exception as exc:
                    remote = None
                    failures.append(str(exc))
            if remote is None:
                raise ValueError('; '.join(failures))
            validate_catalog(remote)
            updated = datetime.now(timezone.utc).isoformat()
            atomic_json(self.cache_path(url), {"catalog": remote, "updatedAt": updated})
            self._set(remote, {"mode": "remote", "stale": False, "updatedAt": updated, "backup": used_backup}, url)
            LOG.info("资源目录同步成功：%s 条帖子", len(remote["posts"]))
        except Exception as exc:
            LOG.warning("资源同步失败，保留已保存目录：%s", exc)
            with self.lock:
                self.current_meta = {**self.current_meta, "mode": "remote", "stale": True}
        return interval

    def snapshot(self):
        # 本地目录修改后刷新即生效。远程源由后台定时更新。
        try:
            url, _, _ = self.settings()
            if not url:
                self._set(read_json(self.data / "content.json", validate=True), {"mode": "local", "stale": False})
        except (ValueError, OSError, TypeError):
            pass  # 编辑到一半时仍提供上次有效内容。
        with self.lock:
            result = copy.deepcopy(self.current)
            result["_sync"] = dict(self.current_meta)
        return result

    def worker(self):
        next_sync = 0
        last_config = None
        while not self.closed.is_set():
            try:
                config_text = (self.data / "source.json").read_bytes()
                if config_text != last_config or time.monotonic() >= next_sync:
                    interval = self.sync_once()
                    next_sync = time.monotonic() + interval
                    last_config = config_text
            except Exception as exc:
                LOG.warning("目录配置读取失败，保留上次有效目录：%s", exc)
            self.closed.wait(5)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def get_request(self):
        conn, address = super().get_request()
        conn.settimeout(10)
        return conn, address


class Handler(BaseHTTPRequestHandler):
    server_version = "Guangya/1.0"
    sys_version = ""

    def do_GET(self):
        self.serve()

    def do_HEAD(self):
        self.serve(head=True)

    def send_bytes(self, data, mime, head=False):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store" if mime.startswith("application/json") else "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' https:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'")
        self.end_headers()
        if not head:
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def serve(self, head=False):
        store = self.server.store
        path = unquote(urlsplit(self.path).path)
        if '\x00' in path:
            return self.send_error(400)
        if path == GATEWAY_PREFIX:
            self.send_response(308)
            self.send_header('Location', GATEWAY_PREFIX + '/')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if path.startswith(GATEWAY_PREFIX + '/'):
            path = path[len(GATEWAY_PREFIX):]
        if path == "/content.json":
            snapshot = store.snapshot()
            data = json.dumps(snapshot, ensure_ascii=False, allow_nan=False).encode()
            return self.send_bytes(data, "application/json; charset=utf-8", head)
        if path.startswith('/images/'):
            media = getattr(self.server, 'media', None)
            if not media:
                return self.send_error(404)
            try:
                raw, mime = media.get(path[8:])
                return self.send_bytes(raw, mime, head)
            except KeyError:
                return self.send_error(404)
            except Exception:
                return self.send_error(502, 'Image temporarily unavailable')
        if path in ("/", "/index.html"):
            target = store.web / "index.html"
        elif path in ("/styles.css", "/app.js", "/core.js"):
            target = store.web / path[1:]
        elif path.startswith(("/assets/", "/vendor/", "/media/")):
            base = store.data / "media" if path.startswith("/media/") else store.web / path.split("/")[1]
            target = base / path.split("/", 2)[2]
            resolved = target.resolve()
            if not resolved.is_relative_to(base.resolve()) or target.is_symlink():
                return self.send_error(404)
            if path.startswith("/media/") and target.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif"):
                return self.send_error(404)
        else:
            return self.send_error(404)
        if not target.is_file():
            return self.send_error(404)
        mime = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}.get(target.suffix.lower(), mimetypes.guess_type(target)[0] or "application/octet-stream")
        try:
            return self.send_bytes(target.read_bytes(), mime, head)
        except OSError:
            return self.send_error(404)

    def log_message(self, fmt, *args):
        # 不记录分享链接、搜索关键词或访客 IP。
        if len(args) > 1 and str(args[1]) not in ("200", "304"):
            LOG.info("HTTP 请求状态：%s", args[1])


def main():
    parser = argparse.ArgumentParser()
    base = Path(__file__).resolve().parent
    parser.add_argument("--web", type=Path, default=base / "web")
    parser.add_argument("--data", type=Path, default=base / "local-data")
    parser.add_argument("--cache", type=Path, default=base / "local-cache")
    parser.add_argument("--bind", default="127.0.0.1")
    # 未声明固定 service_port 时，fnOS 会传入空字符串。
    # 保持字符串默认值，让 argparse 在没有 --port 时才转换；显式端口始终优先。
    parser.add_argument("--port", type=int, default=(os.environ.get("TRIM_SERVICE_PORT") or "").strip() or "6575")
    parser.add_argument('--socket', type=Path, help='fnOS 桌面统一网关的 Unix socket（独立端口同时保留）')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    store = CatalogStore(args.web, args.data, args.cache)
    server = Server((args.bind, args.port), Handler)
    server.store = store
    server.media = MediaProxy(args.cache, check_remote_url, SafeRedirect)
    unix_server = None
    if args.socket:
        if not hasattr(socketserver, 'ThreadingUnixStreamServer'):
            server.server_close()
            raise RuntimeError('此环境不支持 Unix socket；本机预览请省略 --socket')
        socket_path = args.socket.absolute()
        if socket_path.exists() or socket_path.is_symlink():
            info = socket_path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                server.server_close()
                raise RuntimeError('网关 socket 路径已被其他文件占用')
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(.5)
                try:
                    probe.connect(str(socket_path))
                except OSError as exc:
                    if exc.errno not in (errno.ECONNREFUSED, errno.ENOENT):
                        server.server_close()
                        raise RuntimeError('无法确认旧 socket 已停止，保留原路径') from exc
                    socket_path.unlink()
                else:
                    server.server_close()
                    raise RuntimeError('网关 socket 已有服务运行')
        try:
            unix_server = socketserver.ThreadingUnixStreamServer(str(socket_path), Handler)
            unix_server.daemon_threads = True
            unix_server.store = store
            unix_server.media = server.media
            # 官方 Native 示例使用 0666，使系统网关能够连接包用户创建的 socket。
            os.chmod(socket_path, 0o666)
            threading.Thread(target=unix_server.serve_forever, daemon=True).start()
        except Exception:
            server.server_close()
            raise
    worker = threading.Thread(target=store.worker, daemon=True)
    worker.start()
    LOG.info("光鸭资源已启动：http://%s:%s", args.bind, server.server_port)
    def terminate(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, terminate)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        store.closed.set()
        server.server_close()
        if unix_server:
            unix_server.shutdown()
            unix_server.server_close()
            if socket_path.exists() and stat.S_ISSOCK(socket_path.lstat().st_mode):
                socket_path.unlink()


if __name__ == "__main__":
    main()
