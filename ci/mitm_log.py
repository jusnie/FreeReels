"""mitmproxy addon: dump every request/response the app makes.

Written for the CI probe that answers "why does the app get
'Authentication failed or unauthorized' on every content call".
"""
import json
import os

OUT = os.environ.get('MITM_LOG', 'mitm.txt')


def _write(line):
    with open(OUT, 'a') as f:
        f.write(line + '\n')


def request(flow):
    hdrs = {k: v for k, v in flow.request.headers.items()
            if k.lower() not in ('cookie', 'user-agent')}
    _write(f'>>> {flow.request.method} {flow.request.url}')
    _write(f'    headers: {json.dumps(hdrs)[:1500]}')
    if flow.request.content:
        body = flow.request.get_text(strict=False) or ''
        _write(f'    body: {body[:800]}')


def response(flow):
    body = flow.response.get_text(strict=False) or ''
    _write(f'<<< {flow.response.status_code} {flow.request.pretty_url[:200]}')
    _write(f'    resp: {body[:600]}')
