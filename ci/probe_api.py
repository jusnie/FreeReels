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

    # /user/login takes a LoginModel: deviceId, deviceName, infos, smDeviceId,
    # type, ydToken (ydToken = Yidun 易盾 anti-fraud token, smDeviceId = Shumei).
    print('=== login matrix on /frv2-api/user/login ===')
    lines.append('=== login matrix on /frv2-api/user/login ===')
    P = '/frv2-api'
    full = {'deviceId': DEVICE_ID, 'deviceName': 'Pixel 7', 'infos': '{}',
            'smDeviceId': '', 'type': '0', 'ydToken': ''}
    probes = [
        ('GET', f'{P}/drama/info_v2', {'drama_id': '1'}, None, None),
        ('POST', f'{P}/user/login', None, dict(full), None),
        ('POST', f'{P}/user/login', None, dict(full, type='1'), None),
        ('POST', f'{P}/user/login', None, dict(full, type='2'), None),
        ('POST', f'{P}/user/login', None, dict(full, type='3'), None),
        ('POST', f'{P}/user/login', None,
         {'deviceId': DEVICE_ID, 'deviceName': 'Pixel 7', 'type': '0'}, None),
        ('POST', f'{P}/user/login', None,
         dict(full, ydToken='0' * 32, smDeviceId='0' * 32), None),
        ('POST', f'{P}/user/login', None,
         dict(full, infos='{"model":"Pixel 7","os":"14"}'), None),
        ('POST', f'{P}/risk/yidun/check', None, {'token': ''}, None),
        ('GET', f'{P}/user/profilev2', None, None, None),
        ('GET', f'{P}/welfare/v2/guide-login', {'type': '0'}, None, None),
        ('POST', f'{P}/user/logout', None, dict(full), None),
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
