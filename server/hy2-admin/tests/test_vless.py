import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit, unquote

import pytest
import yaml
from cryptography.fernet import Fernet

import privileged_helper
import vless_sync
from client_api import digest, now
from db import connect
from subscriptions import render_subscription
from test_app import env, user, device, post, query, subscription
from vless import device_uuid, node, public_settings, uri


SETTINGS = {'server': '43.163.70.144', 'port': 443, 'server_name': 'www.microsoft.com',
            'public_key': 'a' * 43, 'short_id': '12345678'}


def configure(env, tmp_path):
    path = tmp_path / 'public.json'
    path.write_text(json.dumps(SETTINGS))
    env[0].config['VLESS_PUBLIC_CONFIG'] = str(path)
    return path


def test_device_identity_and_public_settings(tmp_path):
    assert device_uuid('a', 'b') == '88cc21f6-9077-484b-a235-75691a60ef67'
    assert device_uuid('a', 'b') != device_uuid('b', 'b')
    assert device_uuid('a', 'b') != device_uuid('a', 'c')
    assert node(None, 'a', 'b', 'n') is None
    assert public_settings(None) is None
    p = tmp_path / 'public.json'; p.write_text(json.dumps(SETTINGS))
    assert public_settings(p) == SETTINGS
    value = node(SETTINGS, 'a', 'b', '名称\n,=')
    parsed = urlsplit(uri(value))
    assert parsed.username == device_uuid('a', 'b')
    assert parsed.hostname == SETTINGS['server'] and parsed.port == 443
    assert unquote(parsed.fragment) == '名称\n,= · TCP 备用'
    assert parse_qs(parsed.query) == {'type':['tcp'], 'security':['reality'], 'encryption':['none'],
        'sni':['www.microsoft.com'], 'fp':['chrome'], 'pbk':['a'*43], 'sid':['12345678'], 'flow':['xtls-rprx-vision']}


@pytest.mark.parametrize('kind', ['hy2', 'shadowrocket', 'qingzhou', 'mihomo', 'sing-box', 'shadowrocket-full'])
def test_all_formats_keep_old_node_and_add_tcp(kind):
    tcp = node(SETTINGS, 'a', 'b', '设备')
    body = render_subscription(kind, 'a', 'proxy.example', 443, 'b', vless=tcp)
    if kind in ('hy2', 'shadowrocket'):
        assert body.splitlines()[0].startswith('hysteria2://')
        assert body.splitlines()[1] == uri(tcp)
    elif kind == 'qingzhou':
        config = json.loads(body)
        assert len(config['nodes']) == 2 and config['nodes'][1] == uri(tcp)
        original = json.loads(render_subscription(kind, 'a', 'proxy.example', 443, 'b'))
        assert config['configurationJSON'] == original['configurationJSON'] and config['revision'] == original['revision']
    elif kind == 'mihomo':
        config = yaml.safe_load(body)
        assert len(config['proxies']) == 2
        assert config['proxies'][0]['type'] == 'hysteria2'
        assert config['proxies'][1] == {'name': tcp['name'], 'type':'vless', 'server':SETTINGS['server'], 'port':443,
            'uuid':tcp['uuid'], 'network':'tcp', 'tls':True, 'flow':'xtls-rprx-vision', 'servername':'www.microsoft.com',
            'client-fingerprint':'chrome', 'reality-opts':{'public-key':'a'*43, 'short-id':'12345678'}, 'udp':True}
        assert config['proxy-groups'][0]['proxies'] == ['a', tcp['name'], 'DIRECT']
    elif kind == 'sing-box':
        config = json.loads(body)
        assert config['outbounds'][0] == {'type':'selector', 'tag':'proxy', 'outbounds':['hy2','vless-tcp'], 'default':'hy2'}
        assert config['outbounds'][1]['type'] == 'hysteria2' and config['outbounds'][1]['tag'] == 'hy2'
        value = config['outbounds'][-1]
        assert value == {'type':'vless', 'tag':'vless-tcp', 'server':SETTINGS['server'], 'server_port':443,
            'uuid':tcp['uuid'], 'flow':'xtls-rprx-vision', 'tls':{'enabled':True, 'server_name':'www.microsoft.com',
            'utls':{'enabled':True,'fingerprint':'chrome'}, 'reality':{'enabled':True,'public_key':'a'*43,'short_id':'12345678'}}}
    else:
        assert 'PROXY = select, a, 设备 · TCP 备用' in body
        assert '[Proxy]\n设备 · TCP 备用 = vless, 43.163.70.144, 443, username=' + tcp['uuid'] in body
        assert 'reality-pbk=' + 'a'*43 + ', reality-sid=12345678, flow=xtls-rprx-vision, udp=1' in body
        assert 'tls=true, peer=www.microsoft.com' in body
        assert 'FINAL,PROXY' in body


def test_shadowrocket_name_cannot_inject():
    tcp = node(SETTINGS, 'a', 'b', 'bad\n,=')
    body = render_subscription('shadowrocket-full', 'a', 'x', 443, 'b', vless=tcp)
    assert 'bad_ · TCP 备用 = vless' in body
    with pytest.raises(ValueError):
        render_subscription('unknown', 'a', 'x', 443, 'b', vless=tcp)


def test_subscription_device_lifecycle(env, tmp_path):
    configure(env, tmp_path)
    calls = []
    env[0].operations.runner = lambda op, payload: calls.append(op) or {'ok':True}
    u = user(env); a = device(env, u['id']); b = device(env, u['id'], 'Other')
    def tcp(d):
        return subscription(env, d).text.splitlines()[1]
    first = tcp(a)
    assert first != tcp(b) and tcp(a) == first
    assert calls == ['sync-vless'] * 2
    assert subscription(env, a).headers['Cache-Control'] == 'no-store'
    assert post(env, f"/users/{u['id']}/devices/{a['id']}", action='rotate').status_code == 302
    changed = query(env, 'SELECT * FROM devices WHERE id=?', (a['id'],))[0]
    assert subscription(env, a).status_code == 404
    assert tcp(changed) != first
    assert post(env, f"/users/{u['id']}/devices/{a['id']}", action='disable').status_code == 302
    assert subscription(env, changed).status_code == 404 and subscription(env, b).status_code == 200
    assert post(env, f"/users/{u['id']}/devices/{a['id']}", action='enable').status_code == 302
    assert subscription(env, changed).status_code == 200
    assert post(env, f"/users/{u['id']}", action='disable').status_code == 302
    assert subscription(env, b).status_code == 404


def grant_client(env, d):
    token = 'fixture-access-' + d['auth_id']
    code = 'fixture-pairing-' + d['auth_id']
    with closing(connect(env[0].config['DATABASE'])) as conn, conn:
        conn.execute('INSERT INTO client_access VALUES(?,?,?)', (digest(token), d['id'], now()))
        conn.execute('INSERT INTO client_pairings VALUES(?,?,?)', (digest(code), d['id'], now() + 600))
    return {'Authorization': 'Bearer ' + token}, code


@pytest.mark.parametrize('action', ['rotate', 'disable'])
@pytest.mark.parametrize('outcome', ['exception', 'ok_false', 'success'])
def test_device_revocation_commits_before_tcp_sync(env, tmp_path, action, outcome):
    u = user(env)
    d = device(env, u['id'])
    headers, code = grant_client(env, d)
    other = device(env, u['id'], 'Other')
    other_headers, other_code = grant_client(env, other)
    client = env[0].test_client()
    assert client.get('/api/client/v1/me', headers=headers).status_code == 200
    configure(env, tmp_path)
    observed = []

    def sync(operation, payload):
        # 独立连接必须在同步开始时就能读到整笔变更，并能获得写锁。
        with closing(connect(env[0].config['DATABASE'])) as conn:
            conn.execute('PRAGMA busy_timeout=0')
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM devices WHERE id=?', (d['id'],)).fetchone()
            access = conn.execute('SELECT device_id FROM client_access').fetchall()
            pairings = conn.execute('SELECT device_id FROM client_pairings').fetchall()
            pending = conn.execute('SELECT auth_id FROM pending_kicks').fetchall()
            audit = conn.execute('SELECT actor FROM audit_log WHERE action=? AND target=?',
                                 (action + '_device', d['auth_id'])).fetchall()
            observed.append((operation, row['enabled'], row['token_hash'] != d['token_hash'],
                             row['encrypted_password'] != d['encrypted_password'],
                             *[[r[0] for r in rows] for rows in (access, pairings, pending, audit)]))
        if outcome == 'exception':
            raise RuntimeError('同步失败')
        return {'ok': outcome == 'success'}

    env[0].operations.runner = sync
    path = f"/users/{u['id']}/devices/{d['id']}"
    response = post(env, path, action=action)
    rotated = action == 'rotate'
    assert observed == [('sync-vless', int(rotated), rotated, rotated,
                         [other['id']], [other['id']], [d['auth_id']], ['admin'])]
    if outcome == 'success':
        assert response.status_code == 302
    else:
        assert response.status_code == 503 and '资料已保存，TCP 授权待同步' in response.text
        assert query(env, 'SELECT auth_id FROM pending_kicks')[0][0] == d['auth_id']
        assert post(env, '/operations', operation='retry-kicks').status_code == 302
    assert env[3] == [d['auth_id']]
    assert not query(env, 'SELECT * FROM pending_kicks')
    if action == 'disable':
        env[0].operations.runner = lambda *args: {'ok': True}
        assert post(env, path, action='enable').status_code == 302
    assert client.get('/api/client/v1/me', headers=headers).status_code == 401
    assert client.post('/api/client/v1/pair', json={'code': code}).status_code == 401
    assert client.get('/api/client/v1/me', headers=other_headers).status_code == 200
    assert client.post('/api/client/v1/pair', json={'code': other_code}).status_code == 200


def test_device_revocation_rolls_back_on_audit_failure(env, tmp_path):
    d = device(env, user(env)['id'])
    headers, code = grant_client(env, d)
    configure(env, tmp_path)
    env[0].operations.runner = Mock()
    with closing(connect(env[0].config['DATABASE'])) as conn, conn:
        conn.execute("""CREATE TRIGGER reject_audit BEFORE INSERT ON audit_log
                        WHEN NEW.action='rotate_device' BEGIN SELECT RAISE(ABORT, 'audit failed'); END""")
    with pytest.raises(sqlite3.IntegrityError, match='audit failed'):
        post(env, f"/users/{d['user_id']}/devices/{d['id']}", action='rotate')
    env[0].operations.runner.assert_not_called()
    assert query(env, 'SELECT * FROM devices')[0] == d
    assert not query(env, 'SELECT * FROM pending_kicks')
    assert env[1].get('/api/client/v1/me', headers=headers).status_code == 200
    assert env[1].post('/api/client/v1/pair', json={'code': code}).status_code == 200


@pytest.mark.parametrize('failure', [subprocess.TimeoutExpired('sync-vless', 20), {'ok': False}])
def test_manual_sync_records_failure(env, tmp_path, monkeypatch, failure):
    configure(env, tmp_path)
    monkeypatch.setattr(env[0].operations, 'can_sync_vless', lambda: True)
    env[0].operations.runner = Mock(side_effect=[{'vless': 'active'}, failure, {'vless': 'active'}])
    response = post(env, '/operations', operation='sync-vless')
    assert response.status_code == 302
    assert 'TCP 授权同步未完成' in env[1].get(response.location).text
    assert query(env, "SELECT metadata FROM audit_log WHERE action='sync_vless'")[0][0] == 'failed'


def test_edit_metadata_does_not_sync(env, tmp_path):
    configure(env, tmp_path)
    calls = []
    env[0].operations.runner = lambda op, payload: calls.append(op) or {'ok':True}
    u = user(env); d = device(env, u['id'])
    calls.clear()
    assert post(env, f"/users/{u['id']}", action='edit', display_name='新名称', note='备注').status_code == 302
    assert post(env, f"/users/{u['id']}/devices/{d['id']}", action='edit', name='新设备名', platform='macOS', client='qingzhou', note='备注').status_code == 302
    assert calls == []


def test_sync_reads_only_enabled_devices(env):
    u = user(env); a = device(env, u['id']); b = device(env, u['id'])
    fernet = env[0].fernet
    def active(): return vless_sync.users(env[0].config['DATABASE'], fernet)
    assert len(active()) == 2
    post(env, f"/users/{u['id']}/devices/{a['id']}", action='disable')
    assert active() == [{'name':b['auth_id'], 'uuid':device_uuid(b['auth_id'],fernet.decrypt(b['encrypted_password']).decode()), 'flow':'xtls-rprx-vision'}]
    post(env, f"/users/{u['id']}", action='disable')
    assert active() == []


@pytest.mark.parametrize('failure', [None, 'check', 'restart'])
def test_atomic_sync_and_fail_closed(tmp_path, failure):
    path = tmp_path / 'config.json'
    original = {'inbounds':[{'tag':'vless-reality', 'users':[]}], 'other':'unchanged'}
    path.write_text(json.dumps(original))
    calls = []
    def runner(argv, **kwargs):
        calls.append(argv)
        assert kwargs == {'check':True, 'capture_output':True, 'timeout':10}
        if failure and failure in argv: raise subprocess.CalledProcessError(1, argv)
    if failure:
        with pytest.raises(subprocess.CalledProcessError): vless_sync.synchronize(path, [{'uuid':'new'}], runner)
        if failure == 'check':
            assert json.loads(path.read_text()) == original
        else:
            assert calls[-1] == ['systemctl', 'stop', 'qz-vless.service']
            assert json.loads(path.read_text())['inbounds'][0]['users'] == [{'uuid':'new'}]
    else:
        assert vless_sync.synchronize(path, [{'uuid':'new'}], runner)
        assert calls[-1] == ['systemctl', 'restart', 'qz-vless.service']
        assert not vless_sync.synchronize(path, [{'uuid':'new'}], runner)
        assert json.loads(path.read_text())['other'] == 'unchanged'
        assert path.stat().st_mode & 0o777 == 0o600
    assert not list(tmp_path.glob('.sync-*'))


def test_privileged_bridge(monkeypatch, capsys):
    monkeypatch.setattr(privileged_helper.os, 'geteuid', lambda:0)
    monkeypatch.setattr(sys, 'argv', ['helper','sync-vless'])
    runner = Mock(return_value=Mock(returncode=0))
    monkeypatch.setattr(privileged_helper, 'run', runner)
    privileged_helper.main()
    assert runner.call_args.args[0] == ['systemd-run','--quiet','--wait','--collect',
        '--property=EnvironmentFile=/etc/hy2-admin.env', '/opt/hy2-admin/.venv/bin/python', '/opt/hy2-admin/vless_sync.py']
    assert json.loads(capsys.readouterr().out) == {'ok':True}
    runner.return_value.returncode = 1
    with pytest.raises(RuntimeError): privileged_helper.main()


@pytest.mark.parametrize('failure', [False, True])
def test_sync_main_locks_and_stops_on_failure(monkeypatch, tmp_path, failure):
    import builtins
    import fcntl
    key = Fernet.generate_key()
    monkeypatch.setenv('HY2_ENCRYPTION_KEY', key.decode())
    monkeypatch.setenv('HY2_DATABASE', '/database')
    opener = builtins.open
    monkeypatch.setattr(vless_sync, 'open', lambda path, mode: opener(tmp_path/'lock', mode), raising=False)
    lock = Mock()
    monkeypatch.setattr(vless_sync.fcntl, 'flock', lock)
    def read(path, fernet):
        assert path == '/database' and fernet.decrypt(Fernet(key).encrypt(b'x')) == b'x'
        if failure: raise ValueError('bad encrypted password')
        return [{'uuid':'device'}]
    monkeypatch.setattr(vless_sync, 'users', read)
    sync = Mock()
    monkeypatch.setattr(vless_sync, 'synchronize', sync)
    runner = Mock()
    monkeypatch.setattr(vless_sync.subprocess, 'run', runner)
    if failure:
        with pytest.raises(ValueError): vless_sync.main()
        assert runner.call_args.args[0] == ['systemctl','stop','qz-vless.service']
    else:
        vless_sync.main()
        sync.assert_called_once_with('/etc/qz-vless/config.json', [{'uuid':'device'}])
        assert runner.call_args.args[0] == ['systemctl','start','qz-vless.service']
    assert lock.call_args.args[1] == fcntl.LOCK_EX


def test_sync_cli_entrypoint(env, monkeypatch, tmp_path):
    import builtins
    import runpy
    from pathlib import Path
    monkeypatch.setenv('HY2_ENCRYPTION_KEY', env[0].config['ENCRYPTION_KEY'].decode())
    monkeypatch.setenv('HY2_DATABASE', str(env[0].config['DATABASE']))
    opener = builtins.open
    monkeypatch.setattr(builtins, 'open', lambda path, *args, **kwargs:
        opener(tmp_path/'lock' if path == '/run/qz-vless-sync.lock' else path, *args, **kwargs))
    original = Path.read_bytes
    monkeypatch.setattr(Path, 'read_bytes', lambda path:
        b'{"inbounds":[{"tag":"vless-reality","users":[]}]}' if str(path) == '/etc/qz-vless/config.json' else original(path))
    runner = Mock()
    monkeypatch.setattr(vless_sync.subprocess, 'run', runner)
    runpy.run_module('vless_sync', run_name='__main__')
    assert runner.call_args.args[0] == ['systemctl','start','qz-vless.service']


@pytest.mark.parametrize('content', [b'x'*(1024*1024+1), b'{"version":2,"rules":[1]}', b'{"version":1,"rules":[]}'])
def test_full_subscription_rejects_invalid_template(monkeypatch, content):
    import subscriptions
    monkeypatch.setattr(subscriptions, 'Path', lambda *args: Mock(resolve=lambda:Mock(with_name=lambda name:Mock(read_bytes=lambda:content))))
    with pytest.raises(ValueError): render_subscription('qingzhou', 'a', 'x', 443, 'b')


@pytest.mark.parametrize('content', [None, '{', 'null', '[]', '{}', json.dumps({**SETTINGS, 'port': 0}),
                                     json.dumps({**SETTINGS, 'server_name': None})])
def test_bad_public_settings_keep_device_editable_and_reject_subscription(env, tmp_path, content):
    d = device(env, user(env)['id'])
    path = tmp_path / 'broken.json'
    if content is not None:
        path.write_text(content)
    env[0].config['VLESS_PUBLIC_CONFIG'] = path
    url = f"/users/{d['user_id']}/devices/{d['id']}"
    detail = env[1].get(url)
    assert detail.status_code == 200 and 'TCP 备用节点不可用' in detail.text
    assert 'HY2 单通道' not in detail.text and '保存资料' in detail.text
    assert post(env, url, action='edit', name='Renamed', platform='macOS', client='hy2').status_code == 302
    assert 'Renamed' in env[1].get(url).text
    for fmt in ('hy2.txt', 'qingzhou.json', 'mihomo.yaml', 'sing-box.json', 'shadowrocket.conf', 'shadowrocket-full.conf'):
        response = subscription(env, d, fmt)
        assert response.status_code == 503 and 'TCP 备用节点资料不可用' in response.text
        assert 'hysteria2://' not in response.text and '资料已保存' not in response.text
        assert 'Content-Disposition' not in response.headers
