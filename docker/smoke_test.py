"""容器内实际启动后的公开 HTTP 与持久化检查。"""
import argparse
import json
from http.client import RemoteDisconnected
import struct
import time
from urllib.error import URLError, HTTPError
from urllib.request import urlopen

parser = argparse.ArgumentParser()
parser.add_argument('--url', default='http://127.0.0.1:19867')
parser.add_argument('--notice')
args = parser.parse_args()
for attempt in range(30):
    try:
        with urlopen(args.url+'/content.json', timeout=3) as response:
            data = json.load(response)
        break
    except (URLError, TimeoutError, ConnectionError, RemoteDisconnected):
        if attempt == 29:
            raise
        time.sleep(1)
assert data['posts'] and len({p['id'] for p in data['posts']}) == len(data['posts'])
if args.notice:
    assert data['site']['notice'] == args.notice, '数据卷内容未保存'
for card in data['support']['cards']:
    with urlopen(args.url+'/'+card['image'], timeout=5) as response:
        png = response.read()
    assert png[:8] == b'\x89PNG\r\n\x1a\n'
    assert struct.unpack('>II', png[16:24]) == (720, 1080)
for path in ('/source.json', '/.private/signing/developer.key'):
    try:
        urlopen(args.url+path, timeout=3)
        raise AssertionError('不应暴露维护配置或私有文件')
    except HTTPError as error:
        assert error.code == 404
print('Container HTTP, catalog, QR assets and persistence checks passed')
