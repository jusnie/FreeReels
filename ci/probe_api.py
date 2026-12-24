#!/usr/bin/env python3
"""Ask the FreeReels API directly what it wants.

The app's device sign is `md5("8IAcbWyCsVhYv82S2eofRqK1DF3nNDAv" + deviceId)`
(recovered from Lcom/dramawave/core/common/toolkit/y;->b([B) and the login
view model). This script reproduces that and probes the public endpoints with a
few auth shapes, printing the server's own error text, so we stop guessing why
every app request comes back "Authentication failed or unauthorized".
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = 'https://apiv2.free-reels.com'
SALT = '8IAcbWyCsVhYv82S2eofRqK1DF3nNDAv'
OUT = os.environ.get('API_OUT', 'ci/out/api')

DEVICE_ID = hashlib.md5(b'freereels-ci-probe').hexdigest()
SIGN = hashlib.md5((SALT + DEVICE_ID).encode()).hexdigest()


def call(method, path, params=None, body=None, headers=None, timeout=25):
    url = BASE + path
    if params:
        url += ('&' if '?' in url else '?') + urllib.parse.urlencode(params)
    data = None
    hdrs = {'User-Agent': 'okhttp/4.12.0', 'Accept': 'application/json'}
    if body is not None:
        data = json.dumps(body).encode()
        hdrs['Content-Type'] = 'application/json; charset=utf-8'
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(1200).decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read(1200).decode('utf-8', 'replace')
    except Exception as e:                                   # noqa: BLE001
        return 'ERR', repr(e)


def main():
    os.makedirs(OUT, exist_ok=True)
    lines = [f'device_id={DEVICE_ID}', f'sign={SIGN}', '']

    common = {'device_id': DEVICE_ID, 'sign': SIGN, 'platform': 'android',
              'app_version': '3.2.0', 'os_version': '14', 'channel': 'google',
              'timestamp': '1766000000'}

    # the gateway routes on /frv2-api (discovered in the previous run)
    print('=== auth matrix on /frv2-api ===')
    lines.append('=== auth matrix on /frv2-api ===')
    P = '/frv2-api'
    probes = [
        ('GET', f'{P}/drama/info_v2', {'drama_id': '1'}, None, None),
        ('GET', f'{P}/drama/info_v2', dict(common, drama_id='1'), None, None),
        ('GET', f'{P}/drama/info_v2', {'drama_id': '1'}, None,
         {'deviceId': DEVICE_ID, 'sign': SIGN}),
        ('GET', f'{P}/drama/info_v2', {'drama_id': '1'}, None,
         {'device_id': DEVICE_ID, 'sign': SIGN}),
        ('POST', f'{P}/user/login', None,
         {'deviceId': DEVICE_ID, 'deviceName': 'Pixel 7', 'sign': SIGN}, None),
        ('POST', f'{P}/user/login', None,
         {'device_id': DEVICE_ID, 'device_name': 'Pixel 7', 'sign': SIGN}, None),
        ('POST', f'{P}/user/login', None,
         {'deviceId': DEVICE_ID, 'deviceName': 'Pixel 7', 'sign': SIGN},
         {'deviceId': DEVICE_ID, 'sign': SIGN}),
        ('GET', f'{P}/user/short_token', {'deviceId': DEVICE_ID, 'sign': SIGN}, None, None),
        ('GET', f'{P}/user/short_token', {'device_id': DEVICE_ID, 'sign': SIGN}, None, None),
        ('GET', f'{P}/user/risk/check', {'deviceId': DEVICE_ID, 'sign': SIGN}, None, None),
        ('GET', f'{P}/user/config', {'deviceId': DEVICE_ID, 'sign': SIGN}, None, None),
        ('GET', f'{P}/drama/view', {'id': '1', 'deviceId': DEVICE_ID, 'sign': SIGN}, None, None),
        ('GET', f'{P}/drama/hls-key', {'episode_id': '1', 'deviceId': DEVICE_ID,
                                       'sign': SIGN}, None, None),
    ]

    for i, (method, path, params, body, headers) in enumerate(probes, 1):
        status, text = call(method, path, params, body, headers)
        entry = (f'--- probe {i}: {method} {path}\n'
                 f'    params={json.dumps(params)[:200]}\n'
                 f'    headers={json.dumps(headers)}\n'
                 f'    -> {status} {text[:700]}')
        print(entry)
        lines.append(entry)

    with open(f'{OUT}/probes.txt', 'w') as f:
        f.write('\n\n'.join(lines) + '\n')
    print(f'wrote {OUT}/probes.txt')
    return 0


if __name__ == '__main__':
    sys.exit(main())
