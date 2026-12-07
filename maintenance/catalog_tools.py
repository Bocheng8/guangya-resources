"""可随公开目录分发的去重索引与更新批次工具，仅使用 Python 标准库。"""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import unicodedata


def normalized_title(title):
    title = re.sub(r'\{tmdb(?:id=|-)?\d+\}', '', title, flags=re.I)
    return ''.join(c for c in unicodedata.normalize('NFKC', title).casefold() if c.isalnum())


def make_index(data, records=(), previous=None):
    raw = {r['id']: r for r in records}
    old = {r['id']: r for r in (previous or {}).get('resources', [])}
    resources, lookup = [], {}
    for post in data['posts']:
        record = raw.get(post['id'], {})
        shares = list(dict.fromkeys(re.findall(r'https://www\.guangyapan\.com/s/\d+_[A-Za-z0-9]+', post['body'])))
        keys = {'title:' + normalized_title(post['title'])}
        keys.update('share:' + url.split('/s/')[1].split('_')[0] for url in shares)
        keys.update(old.get(post['id'], {}).get('keys', []))
        match = re.search(r'\{tmdb(?:id=|-)\s*(\d+)\}', record.get('title', ''))
        if match:
            keys.add('tmdb:' + ('movie' if record.get('category') == 'movie' else 'tv') + ':' + match[1])
        for source in post.get('sources', []):
            match = re.search(r'themoviedb\.org/(movie|tv)/(\d+)', source)
            if match:
                keys.add('tmdb:' + match[1] + ':' + match[2])
        if post['id'] == 'site-109592':
            keys.add('tmdb:movie:1402')
        item = {k: post[k] for k in ('id', 'title', 'category', 'date')}
        item.update(keys=sorted(keys), shares=shares)
        resources.append(item)
        for key in item['keys']:
            lookup.setdefault(key, []).append(post['id'])
    return {'version': 1, 'resources': resources, 'lookup': lookup}


def advance_history(data, previous=None, now=None):
    """首次建基线；仅未出现过的帖子 ID 计新增，改图改文不增加新增数。"""
    state = copy.deepcopy(previous or {'version': 1, 'seen': {}, 'batches': []})
    stamp = now or datetime.now(timezone.utc).isoformat(timespec='microseconds')
    fingerprints = {p['id']: hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                    for p in data['posts']}
    initial = previous is None
    added = [p for p in data['posts'] if p['id'] not in state['seen']]
    edited = [p['id'] for p in data['posts'] if p['id'] in state['seen'] and state['seen'][p['id']] != fingerprints[p['id']]]
    if initial or added:
        identifier = ('baseline-' if initial else 'update-') + re.sub(r'[^0-9]', '', stamp)
        state['batches'].append({'id': identifier, 'kind': 'baseline' if initial else 'addition',
                                'createdAt': stamp, 'postIds': [p['id'] for p in added], 'posts': copy.deepcopy(added)})
    state['seen'].update(fingerprints)
    latest = next((b for b in reversed(state['batches']) if b['kind'] == 'addition'), None)
    data['updates'] = {'latestBatchId': latest['id'] if latest else None,
                       'batches': [{k: v for k, v in b.items() if k != 'posts'} for b in state['batches']]}
    return state, latest, edited


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def reject_duplicate_resources(index):
    collisions = {key: ids for key, ids in index['lookup'].items()
                  if key.startswith(('tmdb:', 'share:')) and len(set(ids)) > 1}
    if collisions:
        raise ValueError('发现重复作品或重复分享，请核对并合并原帖后更新：' + json.dumps(collisions, ensure_ascii=False))


def export_maintenance(data, output, records=()):
    output = Path(output)
    state_path, index_path = output/'state.json', output/'resource-index.json'
    prior = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else None
    previous_index = json.loads(index_path.read_text(encoding='utf-8')) if index_path.exists() else None
    state, latest, edited = advance_history(data, prior)
    index = make_index(data, records, previous_index)
    reject_duplicate_resources(index)
    dump(state_path, state)
    dump(index_path, index)
    dump(output/'updates/index.json', data['updates'])
    for batch in state['batches']:
        dump(output/'updates'/ (batch['id'] + '.json'), batch)
    dump(output/'updates/latest.json', latest or {'id': None, 'kind': 'none', 'postIds': [], 'posts': []})
    payload = json.dumps(index['resources'], ensure_ascii=False).replace('<', '\\u003c')
    page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>光鸭资源检索表</title><style>body{font:15px system-ui;margin:32px;color:#1d1d1f;background:#f5f5f7}input{padding:12px;width:min(90%,700px);border:1px solid #ccc;border-radius:12px}table{border-collapse:collapse;width:100%;background:white}th,td{text-align:left;padding:12px;border-bottom:1px solid #ddd;overflow-wrap:anywhere}th{position:sticky;top:0;background:#eaf3ff}p{color:#667}td:last-child{max-width:400px}h1{font-size:25px}</style>
<h1>光鸭资源检索表</h1><p>按标题、帖子 ID、TMDB 编号或分享编号搜索。相同作品的不同版本应人工核对，不自动删除。</p>
<input id="q" aria-label="检索资源" placeholder="输入标题、TMDB 编号或分享编号"><p id="count"></p>
<table><thead><tr><th>资源名称</th><th>板块</th><th>帖子 ID</th><th>去重键与分享地址</th></tr></thead><tbody id="rows"></tbody></table>
<script id="data" type="application/json">PAYLOAD</script><script>
const data=JSON.parse(document.getElementById('data').textContent),q=document.getElementById('q'),rows=document.getElementById('rows');
function draw(){const value=q.value.trim().toLocaleLowerCase(),hits=data.filter(p=>JSON.stringify(p).toLocaleLowerCase().includes(value));document.getElementById('count').textContent='总计 '+data.length+' 项，当前匹配 '+hits.length+' 项';rows.replaceChildren();for(const p of hits){const tr=document.createElement('tr');for(const value of [p.title,p.category,p.id,[...p.keys,...p.shares].join(' · ')]){const td=document.createElement('td');td.textContent=value;tr.append(td)}rows.append(tr)}}q.addEventListener('input',draw);draw();</script></html>'''.replace('PAYLOAD', payload)
    (output/'资源检索表.html').write_text(page, encoding='utf-8')
    source = Path(__file__).read_bytes()
    (output/'catalog_tools.py').write_bytes(source)
    return {'indexed': len(index['resources']), 'latestAdded': len(latest['postIds']) if latest else 0, 'editedThisRun': len(edited)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['update', 'search'])
    parser.add_argument('--catalog', default='content.json')
    parser.add_argument('--output', default='maintenance')
    parser.add_argument('--title', default='')
    parser.add_argument('--tmdb', default='', help='例如 movie:1402 或 tv:1399')
    parser.add_argument('--share', default='', help='自有光鸭分享地址或分享数字编号')
    args = parser.parse_args()
    output = Path(args.output)
    if args.action == 'update':
        path = Path(args.catalog)
        data = json.loads(path.read_text(encoding='utf-8'))
        print(json.dumps(export_maintenance(data, output), ensure_ascii=False))
        dump(path, data)
    else:
        index = json.loads((output/'resource-index.json').read_text(encoding='utf-8'))
        keys = []
        if args.title:
            keys.append('title:' + normalized_title(args.title))
        if args.tmdb:
            keys.append('tmdb:' + args.tmdb)
        if args.share:
            keys.append('share:' + args.share.split('/s/')[-1].split('_')[0])
        if not keys:
            parser.error('至少提供 --title、--tmdb 或 --share')
        ids = {identifier for key in keys for identifier in index['lookup'].get(key, [])}
        matches = [p for p in index['resources'] if p['id'] in ids or (args.title and normalized_title(args.title) in normalized_title(p['title']))]
        print(json.dumps({'matches': matches, 'candidateCount': len(matches)}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
