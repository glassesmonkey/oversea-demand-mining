"""Small persistence/identity primitives shared by v2 collectors."""
from __future__ import annotations
import fcntl
import hashlib
import json
import os
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo('Asia/Shanghai')
INTERVENTIONS = {'login_required', 'trial_ended', 'requires_intervention'}


def stamp():
    return datetime.now(SHANGHAI).isoformat()


def run_id():
    return datetime.now(SHANGHAI).strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:10]


def identity(value):
    return hashlib.sha256(str(value).encode()).hexdigest()[:20]


def write_json(path, value):
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()  # This function's regenerable atomic-write temporary file.


def read_jsonl(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]


def jsonl(rows):
    return ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows)


def safe_url(url):
    p = urlsplit(str(url))
    allowed = {'q', 'db', 'device', 'key', 'keyword', 'webSource'}
    query = urlencode([(k, v) for k, v in parse_qsl(p.query) if k in allowed])
    fragment = p.fragment
    if '?' in fragment:
        route, qs = fragment.split('?', 1)
        fragment = route + '?' + urlencode([(k, v) for k, v in parse_qsl(qs) if k in allowed])
    return urlunsplit((p.scheme, p.hostname or '', p.path, query, fragment))


@contextmanager
def provider_lock(provider):
    if provider not in {'sim', 'sem'}:
        raise ValueError('unknown provider')
    path = Path(tempfile.gettempdir()) / f'odm-{os.getuid()}-{provider}.lock'
    with path.open('a+') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f'{provider}: another collector is running') from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def checkpoint(stop_kind, **extra):
    return dict(stop_kind=stop_kind, stopped_at=stamp(),
                resume_not_before=(datetime.now(SHANGHAI).date() + timedelta(days=1)).isoformat()
                if stop_kind == 'quota_exhausted' else None, **extra)


def gate_state(cp, *, retry_intervention=False, today=None):
    if cp.get('stop_kind') in INTERVENTIONS and not retry_intervention:
        return 'intervention'
    date = today or datetime.now(SHANGHAI).date().isoformat()
    if cp.get('stop_kind') == 'quota_exhausted' and date < (cp.get('resume_not_before') or ''):
        return 'wait'
    return 'ready'


def save_capture(out, payload, raw, *, prefix='runs'):
    dest = Path(out) / prefix / run_id()
    dest.mkdir(parents=True)
    raw_path = dest / 'report.raw.txt'
    write_text(raw_path, raw)
    stored = dict(payload, raw_path=str(raw_path.resolve()),
                  raw_sha256=hashlib.sha256(raw.encode()).hexdigest(), collected_at=stamp())
    write_json(dest / 'capture.json', stored)
    return dest, stored
