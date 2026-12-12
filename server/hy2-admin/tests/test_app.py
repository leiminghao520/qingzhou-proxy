import hashlib
import json
from datetime import datetime, timedelta
from contextlib import closing

import pyotp
import pytest
import yaml
from cryptography.fernet import Fernet

from app import create_app, safe_next
from auth_service import create_auth_app
from db import connect, init_db, audit, purge_old_data
from devices import retry_kicks
from metrics import record_sample, overview
from security import PH

TOTP='JBSWY3DPEHPK3PXP'
PASSWORD='test-admin-password'


@pytest.fixture
def env(tmp_path):
    kicked=[]
    cfg={'TESTING':True,'DATABASE':tmp_path/'test.db','SECRET_KEY':'testing-secret','ENCRYPTION_KEY':Fernet.generate_key(),
         'SESSION_COOKIE_SECURE':False,'STATS_URL':'http://stats.test','STATS_SECRET':'test-stats-secret',
         'PUBLIC_BASE_URL':'http://localhost','KICK_RUNNER':lambda url,secret,ids:kicked.extend(ids),
         'OPERATION_RUNNER':lambda op,payload=None:{'ok':True,'hysteria':'active','nginx':'active','auth':'active','generation':'a'}}
    app=create_app(cfg)
    with closing(connect(cfg['DATABASE'])) as conn,conn:
        conn.execute('INSERT INTO admins(username,password_hash,totp_secret,must_change_password) VALUES(?,?,?,0)',
                     ('admin',PH.hash(PASSWORD),app.fernet.encrypt(TOTP.encode())))
    client=app.test_client()
    client.get('/login')
    with client.session_transaction() as session: token=session['csrf_token']
    assert client.post('/login',data={'username':'admin','password':PASSWORD,'totp':pyotp.TOTP(TOTP).now(),'csrf_token':token}).status_code==302
    return app,client,create_auth_app(cfg).test_client(),kicked


def post(env,path,**data):
    client=env[1]
    with client.session_transaction() as session: data['csrf_token']=session['csrf_token']
    return client.post(path,data=data)


def query(env,sql,params=()):
    with closing(connect(env[0].config['DATABASE'])) as conn:
        return conn.execute(sql,params).fetchall()


def user(env,name='alice',role='user'):
    result=post(env,'/users',username=name,display_name=name,role=role,note='test')
    assert result.status_code==302
    return query(env,'SELECT * FROM proxy_users WHERE username=?',(name,))[0]


def device(env,uid,name='Phone',client='hy2'):
    result=post(env,f'/users/{uid}/devices',name=name,platform='iOS / iPadOS',client=client,note='test')
    assert result.status_code==302
    return query(env,'SELECT * FROM devices ORDER BY id DESC LIMIT 1')[0]


def auth(env,d,password=None):
    if password is None: password=env[0].fernet.decrypt(d['encrypted_password']).decode()
    return env[2].post('/auth',json={'auth':d['auth_id']+':'+password}).json['ok']


def subscription(env,d,fmt='hy2.txt'):
    token=env[0].fernet.decrypt(d['encrypted_token']).decode()
    return env[1].get(f'/s/{token}/{fmt}')


def test_login_redirect_csrf_and_expiry(env):
    anonymous=env[0].test_client()
    assert anonymous.get('/users?q=hello').location.endswith('/login?next=/users?q%3Dhello')
    assert anonymous.get('/api/overview').status_code==401
    assert anonymous.post('/login',data={}).status_code==400
    assert env[1].post('/users',data={'username':'x'}).status_code==400
    assert post(env,'/logout').status_code==302
    assert env[1].get('/users').status_code==302


@pytest.mark.parametrize('value', ['https://evil.test','//evil.test','/\\evil.test','javascript:alert(1)','foo'])
def test_safe_next(value):
    assert safe_next(value)=='/'


def test_login_next_and_password_change(env):
    client=env[0].test_client();client.get('/login')
    with client.session_transaction() as s: csrf=s['csrf_token']
    assert client.post('/login?next=/users',data={'csrf_token':csrf,'username':'admin','password':PASSWORD,'totp':pyotp.TOTP(TOTP).now()}).location=='/users'
    assert post(env,'/security',current_password='wrong',totp=pyotp.TOTP(TOTP).now(),new_password='new-password-long').status_code==400
    assert post(env,'/security',current_password=PASSWORD,totp=pyotp.TOTP(TOTP).now(),new_password='new-password-long').status_code==302
    assert query(env,"SELECT action FROM audit_log WHERE action='change_admin_password'")


def test_user_validation_edit_filters_and_duplicates(env):
    u=user(env)
    assert post(env,'/users',username='bad:user',display_name='X').status_code==400
    assert post(env,'/users',username='bob',display_name='X',role='admin').status_code==400
    assert post(env,'/users',username='alice',display_name='Dup').status_code==302
    assert len(query(env,'SELECT * FROM proxy_users'))==1
    assert post(env,f"/users/{u['id']}",action='edit',display_name='New name',note='updated').status_code==302
    assert query(env,'SELECT username,display_name FROM proxy_users')[0]['username']=='alice'
    assert b'New name' in env[1].get('/users?q=New').data
    assert b'New name' not in env[1].get('/users?q=missing').data
    assert post(env,f"/users/{u['id']}",action='nonsense').status_code==400


def test_user_pagination_and_dashboard_preview(env):
    with closing(connect(env[0].config['DATABASE'])) as conn, conn:
        for index in range(25):
            name = f'person{index:02d}'
            conn.execute('INSERT INTO proxy_users(username,display_name,role,encrypted_password,encrypted_token) VALUES(?,?,?,?,?)',
                         (name, name, 'user', b'x', b'y'))
        audit(conn, 'admin', 'first_action', 'person00')
        audit(conn, 'admin', 'latest_action', 'person24')
    first = env[1].get('/users').data
    second = env[1].get('/users?page=2').data
    assert b'person00' in first and b'person19' in first and b'person20' not in first
    assert b'person20' in second and b'person00' not in second
    assert b'person24' in env[1].get('/users?page=999').data
    assert b'person24' in env[1].get('/users?q=person2').data
    assert b'person19' not in env[1].get('/users?q=person2').data
    dashboard = env[1].get('/').data
    assert b'person00' in dashboard and b'person08' not in dashboard
    assert b'latest_action' in dashboard


def test_device_authentication_formats_and_legacy_invalidation(env):
    u=user(env);d=device(env,u['id'])
    assert auth(env,d)
    assert not auth(env,d,'wrong')
    old_token=env[0].fernet.decrypt(u['encrypted_token']).decode()
    assert env[1].get('/s/'+old_token+'/hy2.txt').status_code==404
    assert not env[2].post('/auth',json={'auth':u['username']+':'+env[0].fernet.decrypt(u['encrypted_password']).decode()}).json['ok']
    for fmt,ctype in [('hy2.txt','text/plain'),('shadowrocket.conf','text/plain'),('shadowrocket-full.conf','text/plain'),('mihomo.yaml','application/yaml'),('sing-box.json','application/json')]:
        response=subscription(env,d,fmt)
        assert response.status_code==200 and response.content_type.startswith(ctype)
        assert response.headers['Cache-Control']=='no-store'
        assert response.headers['X-Robots-Tag']=='noindex, nofollow'
    assert subscription(env,d,'unknown').status_code==404
    assert env[1].get(f"/qr/{d['id']}/hy2").content_type=='image/png'
    assert env[1].get(f"/qr/{d['id']}/invalid").status_code==404
    assert len(env[3])==0


def test_device_isolation_disable_and_rotation(env):
    u=user(env);a=device(env,u['id'],'Phone');b=device(env,u['id'],'Laptop')
    path=f"/users/{u['id']}/devices/{a['id']}"
    assert post(env,path,action='disable').status_code==302
    assert not auth(env,a) and auth(env,b)
    assert subscription(env,a).status_code==404 and subscription(env,b).status_code==200
    assert env[3]==[a['auth_id']]
    assert post(env,path,action='enable').status_code==302
    assert auth(env,a)
    assert post(env,path,action='rotate').status_code==302
    new=query(env,'SELECT * FROM devices WHERE id=?',(a['id'],))[0]
    assert new['auth_id']==a['auth_id']
    assert not auth(env,a) and auth(env,new) and auth(env,b)
    assert subscription(env,a).status_code==404 and subscription(env,new).status_code==200
    other=user(env,'bob')
    assert env[1].get(f"/users/{other['id']}/devices/{a['id']}").status_code==404
    assert post(env,f"/users/{other['id']}/devices/{a['id']}",action='disable').status_code==404


def test_parent_enable_preserves_device_disabled_state(env):
    u=user(env);a=device(env,u['id']);b=device(env,u['id'],'Laptop')
    post(env,f"/users/{u['id']}/devices/{a['id']}",action='disable')
    post(env,f"/users/{u['id']}",action='disable')
    assert not auth(env,a) and not auth(env,b)
    post(env,f"/users/{u['id']}",action='enable')
    assert not auth(env,a) and auth(env,b)


def test_owner_requires_second_factor(env):
    u=user(env,'owner','owner');d=device(env,u['id'])
    path=f"/users/{u['id']}/devices/{d['id']}"
    for action in ('rotate','disable'):
        assert post(env,path,action=action).status_code==403
    assert post(env,f"/users/{u['id']}",action='disable').status_code==403
    assert auth(env,d)
    assert post(env,path,action='disable',admin_password=PASSWORD,admin_totp=pyotp.TOTP(TOTP).now()).status_code==302
    assert not auth(env,d)
    assert post(env,f"/users/{u['id']}",action='disable',admin_password=PASSWORD,admin_totp=pyotp.TOTP(TOTP).now()).status_code==302


def test_failed_kick_is_durable_and_fail_closed_until_retry(env):
    u=user(env);d=device(env,u['id']);other=device(env,u['id'],'Other')
    def fail(*args): raise TimeoutError()
    env[0].config['KICK_RUNNER']=fail
    post(env,f"/users/{u['id']}/devices/{d['id']}",action='rotate')
    updated=query(env,'SELECT * FROM devices WHERE id=?',(d['id'],))[0]
    assert not auth(env,d) and not auth(env,updated) and auth(env,other)
    assert query(env,'SELECT attempts FROM pending_kicks')[0]['attempts']==1
    # A new independent auth app sees the committed revocation, even if web restarts.
    auth2=create_auth_app(env[0].config).test_client()
    assert not auth2.post('/auth',json={'auth':updated['auth_id']+':'+env[0].fernet.decrypt(updated['encrypted_password']).decode()}).json['ok']
    env[0].config['KICK_RUNNER']=lambda *args:None
    post(env,'/operations',operation='retry-kicks')
    assert not query(env,'SELECT * FROM pending_kicks')
    assert auth(env,updated)


@pytest.mark.parametrize('payload', [None, [], {}, {'auth':123}, {'auth':'x'}, {'auth':'x'*300}])
def test_auth_malformed_requests(env,payload):
    assert env[2].post('/auth',json=payload).json=={'ok':False}


def test_auth_not_public_and_database_failure(env):
    assert env[2].post('/auth',json={'auth':'a:b'},environ_base={'REMOTE_ADDR':'8.8.8.8'}).status_code==403
    assert env[1].post('/auth',json={'auth':'a:b'}).status_code==404
    assert env[2].post('/auth',data='x'*5000,content_type='application/json').status_code==413
    app=create_auth_app({'DATABASE':'/nonexistent-parent/no.db','ENCRYPTION_KEY':env[0].config['ENCRYPTION_KEY']})
    assert app.test_client().post('/auth',json={'auth':'a:b'}).status_code==503


def test_device_edit_and_bad_inputs(env):
    u=user(env);d=device(env,u['id']);path=f"/users/{u['id']}/devices/{d['id']}"
    assert post(env,path,action='edit',name='Changed',platform='macOS',client='mihomo',note='updated').status_code==302
    assert query(env,'SELECT name FROM devices')[0]['name']=='Changed'
    assert post(env,path,action='unknown').status_code==400
    assert post(env,f"/users/{u['id']}/devices",name='',platform='macOS',client='hy2').status_code==400
    assert post(env,f"/users/{u['id']}/devices",name='x',platform='bad',client='hy2').status_code==400
    assert env[1].get('/users/9999').status_code==404
    other=device(env,u['id'],'Hiddify device',client='hiddify')
    assert env[1].get(f"/users/{u['id']}/devices/{other['id']}").status_code==200


def test_all_pages_and_filters_render(env):
    u=user(env);d=device(env,u['id'])
    for path in ('/','/?period=7d','/?period=30d','/users','/users?status=1',f"/users/{u['id']}",f"/users/{u['id']}/devices/{d['id']}",'/operations','/audit','/security'):
        assert env[1].get(path).status_code==200,path
    for kind in ('hy2','shadowrocket','shadowrocket-full','mihomo','sing-box','unknown'):
        assert env[1].get(f"/users/{u['id']}/devices/{d['id']}?client={kind}").status_code==200
    assert env[1].get('/api/overview').json['metrics']['online'] is None
    assert env[1].get('/audit?start=invalid').status_code==400
    assert env[1].get('/audit?start=2026-01-01&end=2026-12-31&action=create_device&page=2').status_code==200
    assert post(env,'/operations',operation='rollback').status_code==400
    assert post(env,'/operations',operation='reload').status_code==302


def test_audit_filters_pagination_and_sensitive_data(env):
    u=user(env);d=device(env,u['id'])
    with closing(connect(env[0].config['DATABASE'])) as conn,conn:
        for i in range(65): audit(conn,'admin','edit_user','alice')
        with pytest.raises(ValueError): audit(conn,'admin','x','alice','password=secret')
        conn.execute("INSERT INTO audit_log(actor,action,created_at) VALUES('old','old','2000-01-01')")
        purge_old_data(conn,180)
    assert not query(env,"SELECT 1 FROM audit_log WHERE actor='old'")
    assert env[1].get('/audit?action=edit_user&target=alice&page=2').status_code==200
    records=str([dict(r) for r in query(env,'SELECT * FROM audit_log')])
    assert env[0].fernet.decrypt(d['encrypted_password']).decode() not in records
    assert env[0].fernet.decrypt(d['encrypted_token']).decode() not in records


def test_statistics_deltas_duplicates_restarts_gaps_and_no_traffic_online(env):
    u=user(env);d=device(env,u['id'])
    start=datetime(2026,9,20,2,0)
    with closing(connect(env[0].config['DATABASE'])) as conn:
        def sample(minute,tx,rx,gen='a',online=1):
            record_sample(conn,{d['auth_id']:{'tx':tx,'rx':rx}},{d['auth_id']:online},gen,start+timedelta(minutes=minute))
        sample(0,100,200);sample(1,150,300);sample(1,999,999)
        assert conn.execute('SELECT COUNT(*) FROM metric_samples').fetchone()[0]==2
        latest=conn.execute('SELECT * FROM device_samples ORDER BY sample_id DESC LIMIT 1').fetchone()
        assert (latest['delta_tx'],latest['delta_rx'])==(50,100)
        sample(2,10,20,'b') # new generation, do not bridge reset
        sample(3,20,40,'b')
        sample(4,1,2,'b') # counter reset even without generation change
        sample(7,11,22,'b') # missed collection gap
        record_sample(conn,None,None,None,start+timedelta(minutes=8))
        sample(9,31,42,'b')
        sample(10,31,42,'b') # online, but no additional traffic
        assert conn.execute('SELECT SUM(delta_tx),SUM(delta_rx) FROM device_samples').fetchone()[:]==(60,120)
        latest=conn.execute('SELECT * FROM device_samples ORDER BY sample_id DESC LIMIT 1').fetchone()
        assert latest['online']==1 and latest['delta_tx']==0
        result=overview(conn,now=start+timedelta(minutes=10))
        assert result['tx']==60 and result['rx']==120 and result['online']==1 and not result['complete']
        assert overview(conn,user_id=u['id'],now=start+timedelta(minutes=10))['rx']==120
        assert overview(conn,device_id=d['id'],now=start+timedelta(minutes=10))['rx']==120
        assert overview(conn,now=start+timedelta(minutes=14))['online'] is None
    assert query(env,'SELECT last_online_at FROM devices')[0]['last_online_at']=='2026-09-20 02:10:00'


def test_online_without_traffic_and_retention(env):
    u=user(env);d=device(env,u['id'])
    with closing(connect(env[0].config['DATABASE'])) as conn:
        record_sample(conn,{}, {d['auth_id']:2},'a',datetime(2000,1,1))
        assert conn.execute('SELECT online,tx FROM device_samples').fetchone()[:]==(2,0)
        purge_old_data(conn,180);conn.commit()
        assert conn.execute('SELECT COUNT(*) FROM device_samples').fetchone()[0]==0
    init_db(env[0].config['DATABASE']) # idempotent migration preserves existing records
    assert len(query(env,'SELECT * FROM devices'))==1

def test_fail_closed_and_uri_encoding(tmp_path):
    import pytest
    with pytest.raises(RuntimeError): create_app({'DATABASE':tmp_path/'z.db','SECRET_KEY':'x','ENCRYPTION_KEY':None})
    from subscriptions import render_subscription
    assert 'alice%3Apa%2Fss' in render_subscription('hy2','alice','x',443,'pa/ss')
    mihomo = yaml.safe_load(render_subscription('mihomo','alice','x',443,'pa/ss'))
    assert mihomo['proxies'][0]['password'] == 'alice:pa/ss'
    assert mihomo['proxy-groups'][0]['proxies'][0] == 'alice'
    assert mihomo['rules'][-1] == 'MATCH,PROXY'
    assert mihomo['dns']['fallback'][0].endswith('#PROXY')
    singbox = json.loads(render_subscription('sing-box','alice','x',443,'pa/ss'))
    assert singbox['outbounds'][0]['password'] == 'alice:pa/ss'
    assert singbox['route']['final'] == 'proxy'
    assert singbox['dns']['final'] == 'dns-global'

def test_complete_client_configs_and_safe_shadowrocket_label():
    from subscriptions import render_subscription
    shadowrocket = render_subscription('shadowrocket-full','alice','x',443,'secret',display_name='A,=\nB')
    assert '[General]' in shadowrocket
    assert '[Proxy]' in shadowrocket
    assert '[Proxy Group]' in shadowrocket
    assert '[Rule]' in shadowrocket
    assert 'FINAL,PROXY' in shadowrocket
    assert 'A_B = hysteria2' in shadowrocket

    import pytest
    with pytest.raises(ValueError):
        render_subscription('unknown','alice','x',443,'secret')

def test_subscription_output_snapshots():
    from subscriptions import render_subscription
    expected = {
        'qingzhou': 'b72055f9e514e3644b58ad25bc82ab876a99679b97b61525127e50fb80a802a8',
        'hy2': 'c547f3ea07cf643ffc897681f70c63a84b8d1ae0b9f14ed2554ecb8f3d9e8177',
        'shadowrocket': 'c547f3ea07cf643ffc897681f70c63a84b8d1ae0b9f14ed2554ecb8f3d9e8177',
        'shadowrocket-full': '318b40d79ca0aab63bcab273619a3baa0956ce5a827b38a3cda5de61924fc1d2',
        'mihomo': 'a6694a2ee6485bc538ef912153bdef820c68429614730c525597a3b9f0519260',
        'sing-box': 'ee9ef7fa593aafb2ca0298e268d69101bd305070bc38d0d1e84fb6022803cff8',
    }
    for kind, digest in expected.items():
        body = render_subscription(
            kind, 'alice', 'proxy.example.com', 443, 'secret',
            tls_sni='sni.example.com', display_name='测试节点',
        )
        assert hashlib.sha256(body.encode()).hexdigest() == digest


def test_hy2_tuning():
    from subscriptions import hy2_tuning, render_subscription
    assert hy2_tuning('', '', '') is None
    with pytest.raises(ValueError):
        hy2_tuning('99999', '', '')
    with pytest.raises(ValueError):
        hy2_tuning('40000-49999', '0', '')
    tuning = hy2_tuning('40000-49999', '50', '200')
    assert tuning == {'ports': '40000-49999', 'up': 50, 'down': 200}
    hy2_uri = render_subscription('hy2', 'alice', 'proxy.example', 443, 'sec', tuning=tuning)
    assert 'mport=40000-49999' in hy2_uri and 'upmbps=50' in hy2_uri and 'downmbps=200' in hy2_uri
    sb = json.loads(render_subscription('sing-box', 'alice', 'proxy.example', 443, 'sec', tuning=tuning))
    assert 'server_port' not in sb['outbounds'][0] and sb['outbounds'][0]['server_ports'] == ['40000:49999']


def test_shadowrocket_import(env, monkeypatch):
    from base64 import urlsafe_b64decode
    from urllib.parse import parse_qs
    import qrcode
    payloads = []
    make = qrcode.make
    monkeypatch.setattr(qrcode, 'make', lambda data: payloads.append(data) or make(data))
    from app import shadowrocket_import_link, shadowrocket_sub_uri
    u = user(env)
    d = device(env, u['id'], name='SRPhone', client='shadowrocket')
    env[0].config['SHADOWROCKET_TITLE'] = '洛杉矶节点'
    page = env[1].get(f"/users/{u['id']}/devices/{d['id']}?client=shadowrocket").data.decode()
    assert 'shadowrocket://add/sub://' in page and 'remark=' in page and '「洛杉矶节点」' in page
    assert env[1].get(f"/qr/{d['id']}/shadowrocket").content_type == 'image/png'
    original = 'http://localhost/s/' + env[0].fernet.decrypt(d['encrypted_token']).decode() + '/shadowrocket.conf'
    sub_uri, = payloads
    assert sub_uri.startswith('sub://') and sub_uri == shadowrocket_sub_uri(original, '洛杉矶节点')
    encoded, query_string = sub_uri[6:].split('?')
    assert urlsafe_b64decode(encoded).decode() == original
    assert parse_qs(query_string) == {'remark': ['洛杉矶节点']}
    assert shadowrocket_import_link(original, '洛杉矶节点') == 'shadowrocket://add/' + sub_uri
    assert 'shadowrocket://add/' + sub_uri in page
    env[0].config['SHADOWROCKET_TITLE'] = ''
    env[1].get(f"/qr/{d['id']}/shadowrocket")
    assert payloads[-1] == original


@pytest.mark.parametrize('ports', ['0', '65536', '20-10', '80,', '1,,2', '1-2-3'])
def test_invalid_tuning_range(ports):
    from subscriptions import hy2_tuning
    with pytest.raises(ValueError):
        hy2_tuning(ports)


def test_tuning_format_matrix(env):
    from subscriptions import FORMATS, hy2_tuning, render_subscription
    d = device(env, user(env)['id'])
    path = f"/users/{d['user_id']}/devices/{d['id']}"
    for ports in ('', '444,1000-2000'):
        tuning = env[0].config['HY2_TUNING'] = hy2_tuning(ports, '25', '70')
        for kind in FORMATS:
            args = kind, 'alice', 'proxy.example', 443, 'secret'
            body = render_subscription(*args, tuning=tuning)
            page = env[1].get(path+'?client='+kind).text
            if kind == 'shadowrocket-full':
                assert body == render_subscription(*args)
                assert '此格式使用单端口' in page and '带宽提示' not in page
                continue
            assert '↑25 / ↓70 Mbps' in page and ('端口跳跃范围' in page) == bool(ports)
            if kind == 'sing-box':
                node = json.loads(body)['outbounds'][0]
                assert (node['up_mbps'], node['down_mbps']) == (25, 70)
                assert node.get('server_ports') == (['444:444', '1000:2000'] if ports else None)
            elif kind == 'mihomo':
                node = yaml.safe_load(body)['proxies'][0]
                assert (node['up'], node['down'], node.get('ports')) == ('25 Mbps', '70 Mbps', ports or None)
            else:
                uri = json.loads(body)['nodes'][0] if kind == 'qingzhou' else body
                assert 'upmbps=25&downmbps=70' in uri and ('mport=444,1000-2000' in uri) == bool(ports)
    env[0].config['HY2_TUNING'] = hy2_tuning('', '25')
    assert '↑25 / ↓— Mbps' in env[1].get('/operations').text


def test_devices_page_scoped_overview_fuzzy_audit(env, monkeypatch):
    # 固定在北京时间中午，避免采样跨过今日用量的零点边界。
    monkeypatch.setattr('metrics.utcnow', lambda: datetime(2026, 12, 1, 4, 0))
    u1 = user(env, 'alice')
    u2 = user(env, 'bob')
    d1 = device(env, u1['id'], name='MacBookPro', client='mihomo')
    d2 = device(env, u2['id'], name='PixelPhone', client='hy2')
    with closing(connect(env[0].config['DATABASE'])) as conn, conn:
        from metrics import utcnow
        start = utcnow() - timedelta(minutes=3)
        record_sample(conn, {d1['auth_id']: {'tx': 100, 'rx': 200}, d2['auth_id']: {'tx': 50, 'rx': 80}}, {d1['auth_id']: 1}, 'g1', start)
        record_sample(conn, {d1['auth_id']: {'tx': 300, 'rx': 600}, d2['auth_id']: {'tx': 90, 'rx': 160}}, {d1['auth_id']: 1}, 'g1', start + timedelta(minutes=1))

    # 全局设备页、筛选与模糊匹配
    res = env[1].get('/devices?q=MacBook')
    assert res.status_code == 200 and b'MacBookPro' in res.data and b'PixelPhone' not in res.data
    assert b'400.0 B' in res.data
    assert env[1].get('/devices?status=enabled&platform=iOS+%2F+iPadOS').status_code == 200
    assert b'400.0 B' in env[1].get('/users').data

    # 作用域流量 API 校验
    assert env[1].get(f"/api/overview?period=7d&user_id={u1['id']}").json['metrics']['rx'] == 400
    assert env[1].get(f"/api/overview?period=30d&device_id={d2['id']}").json['metrics']['rx'] == 80
    assert env[1].get('/api/overview?user_id=bad').status_code == 400
    assert env[1].get('/api/overview?device_id=99999').status_code == 404

    # 审计目标模糊筛选
    assert b'alice' in env[1].get('/audit?target=LIC').data


def test_operations_cache_and_vless(env, tmp_path, monkeypatch):
    u1 = user(env, 'alice')
    d1 = device(env, u1['id'], name='MacBookPro', client='mihomo')
    with closing(connect(env[0].config['DATABASE'])) as conn, conn:
        conn.execute('INSERT INTO client_cache VALUES(?,?,?)', ('status', json.dumps({'certificate_expires': 1900000000, 'resources': {'load': 0.25, 'memory_available': 1024**3, 'disk_free': 10*1024**3}}), 1790000000))
        conn.execute('INSERT INTO client_cache VALUES(?,?,?)', ('billing', json.dumps({'configured': True, 'instance_id': 'lhins-test', 'resource_type': 'lighthouse', 'packages': [{'id': 'pkg-1', 'total_gb': 1000, 'remaining_gb': 800, 'cycle': '2026-12/2027-01', 'status': 'NORMAL'}]}), 1790000000))

    # VLESS 未启用时 sync-vless 返回 400；启用但无 can_sync_vless 时隐藏按钮，有则显示
    assert post(env, '/operations', operation='sync-vless').status_code == 400
    vless_cfg = tmp_path / 'vless.json'
    vless_cfg.write_text(json.dumps({'server': '1.2.3.4', 'port': 443, 'server_name': 'www.microsoft.com', 'public_key': 'k', 'short_id': 's'}))
    env[0].config['VLESS_PUBLIC_CONFIG'] = str(vless_cfg)
    assert '手动同步 TCP 授权' not in env[1].get('/operations').data.decode()
    calls = []
    env[0].operations.runner = lambda op, payload=None: calls.append(op) or {'ok': True, 'vless': 'active'}
    monkeypatch.setattr(env[0].operations, 'can_sync_vless', lambda: False)
    assert '手动同步 TCP 授权' not in env[1].get('/operations').text
    assert post(env, '/operations', operation='sync-vless').status_code == 403
    assert 'sync-vless' not in calls
    monkeypatch.setattr(env[0].operations, 'can_sync_vless', lambda: True)
    calls.clear()
    assert post(env, '/operations', operation='sync-vless').status_code == 302
    assert calls == ['status', 'sync-vless']
    assert query(env, "SELECT metadata FROM audit_log WHERE action='sync_vless'")[0][0] == 'success'
    ops_html = env[1].get('/operations').data.decode()
    assert 'lhins-test' in ops_html and 'pkg-1' in ops_html and '手动同步 TCP 授权' in ops_html
    detail_html = env[1].get(f"/users/{u1['id']}/devices/{d1['id']}").data.decode()
    assert 'vless://' in detail_html and 'VLESS Reality TCP' in detail_html


@pytest.mark.parametrize('fmt', ['qingzhou.json', 'hy2.txt', 'shadowrocket.conf',
                                  'shadowrocket-full.conf', 'mihomo.yaml', 'sing-box.json'])
def test_subscription_reports_only_own_observed_usage(env, fmt):
    owner = user(env)
    first = device(env, owner['id'], name='First')
    second = device(env, owner['id'], name='Second')
    start = datetime(2026, 10, 21, 10, 0)
    with closing(connect(env[0].config['DATABASE'])) as conn:
        record_sample(conn, {first['auth_id']: {'tx': 100, 'rx': 200},
                             second['auth_id']: {'tx': 9000, 'rx': 8000}}, {}, 'a', start)
        record_sample(conn, {first['auth_id']: {'tx': 140, 'rx': 270},
                             second['auth_id']: {'tx': 9900, 'rx': 8800}}, {}, 'a', start+timedelta(minutes=1))
        # 重启及缺失采样后的未知增量不纳入用量，后续有效增量继续累加。
        record_sample(conn, {first['auth_id']: {'tx': 5, 'rx': 10}}, {}, 'b', start+timedelta(minutes=2))
        record_sample(conn, {first['auth_id']: {'tx': 8, 'rx': 15}}, {}, 'b', start+timedelta(minutes=3))
    result = subscription(env, first, fmt)
    assert result.status_code == 200
    mime = {'json': 'application/json', 'yaml': 'application/yaml'}.get(fmt.split('.')[-1], 'text/plain')
    assert result.content_type == mime + '; charset=utf-8'
    assert result.headers['Content-Disposition'] == f'attachment; filename="{fmt}"'
    assert result.headers['Qingzhou-Client-API'] == '/api/client/v1'
    assert result.headers['Subscription-Userinfo'] == 'upload=43; download=75'
    assert result.headers['Cache-Control'] == 'no-store'
    assert subscription(env, second, fmt).headers['Subscription-Userinfo'] == 'upload=900; download=800'
    assert env[0].test_client().get('/s/invalid/'+fmt).status_code == 404
    assert post(env, f"/users/{owner['id']}/devices/{first['id']}", action="disable").status_code == 302
    assert subscription(env, first, fmt).status_code == 404


def test_subscription_unknown_usage_and_observed_zero_are_distinct(env):
    d = device(env, user(env)['id'])
    assert 'Subscription-Userinfo' not in subscription(env, d).headers
    start = datetime(2026, 10, 21, 10, 0)
    with closing(connect(env[0].config['DATABASE'])) as conn:
        record_sample(conn, {d['auth_id']: {'tx': 10, 'rx': 20}}, {}, 'a', start)
        assert 'Subscription-Userinfo' not in subscription(env, d).headers
        record_sample(conn, {d['auth_id']: {'tx': 10, 'rx': 20}}, {}, 'a', start+timedelta(minutes=1))
    assert subscription(env, d).headers['Subscription-Userinfo'] == 'upload=0; download=0'


def test_chart_links_preserve_format_period_and_scope(env):
    from html import unescape
    import re
    from urllib.parse import parse_qs, urlsplit
    owner = user(env)
    other = user(env, 'bob')
    d = device(env, owner['id'])
    path = f"/users/{owner['id']}/devices/{d['id']}"
    page = env[1].get(path+'?client=shadowrocket&period=7d')
    assert 'name="period" value="7d"' in page.text
    links = re.findall(r'data-period="([^"]+)" href="([^"]+)"', page.text)
    assert [period for period, _ in links] == ['24h', '7d', '30d']
    for period, link in links:
        assert parse_qs(urlsplit(unescape(link)).query) == {'period': [period], 'client': ['shadowrocket']}
    for url in ('/', f"/users/{owner['id']}", path):
        response = env[1].get(url)
        assert 'id="chart-status" role="status"' in response.text
        assert 'type="module"' in response.text and "script-src 'self'" in response.headers['Content-Security-Policy']
        assert response.headers['Cache-Control'] == 'no-store'
    for module in ('theme', 'app', 'navigation', 'forms', 'chart', 'polling'):
        assert env[1].get(f'/static/{module}.js').status_code == 200
    assert env[1].get(f"/api/overview?user_id={other['id']}&device_id={d['id']}").status_code == 404


def test_operations_cache_formats_units_missing_values_and_timezone(env, tmp_path):
    env[0].config['CLIENT_BACKUP_DIR'] = tmp_path
    manifest = tmp_path / 'latest.json'
    manifest.write_text(json.dumps({'name': 'backup-20261201T000000Z.tar.age', 'created_at': '2026-12-01T08:00:00+08:00'}))
    packages = [
        {'id': 'unknown', 'scope': 'instance_package', 'total_gb': 10, 'remaining_gb': None},
        {'id': 'empty', 'scope': 'shared_package', 'total_gb': 10, 'remaining_gb': 0},
        {'id': 'zero', 'unit': 'GiB', 'total_gb': 0, 'remaining_gb': 0},
        {'id': 'partial', 'scope': 'shared_package', 'remaining_gb': 1},
    ]
    with closing(connect(env[0].config['DATABASE'])) as conn, conn:
        conn.execute('INSERT INTO client_cache VALUES(?,?,?)', ('status', '{"resources":{"load":0}}', 0))
        conn.execute('INSERT INTO client_cache VALUES(?,?,?)', ('billing', json.dumps({'configured': True, 'packages': packages}), 0))
    page = env[1].get('/operations').text
    assert '2026-12-01 08:00' in page and '2026-12-01 16:00' not in page
    assert '剩余 — / 总计 10.0 GiB</span>' in page and '剩余 1.0 GB / 总计 —' in page
    assert '剩余 0.0 GB / 总计 10.0 GB（已用 100.0%）' in page
    assert '剩余 0.0 GiB / 总计 0.0 GiB</span>' in page and page.count('<progress') == 1
    assert '实例账单' not in page and '状态：正常' not in page
    manifest.write_text('{"name":"../invalid"}')
    with closing(connect(env[0].config['DATABASE'])) as conn, conn:
        conn.execute("UPDATE client_cache SET value='[' WHERE key='status'")
    page = env[1].get('/operations').text
    assert '暂无客户端状态缓存' in page and '尚无本地加密备份记录' in page and '10.0 GB' in page


def test_usage_pages_batch_only_visible_devices(env, monkeypatch):
    from admin_queries import device_page, user_data, user_page
    path = env[0].config['DATABASE']
    init_db(path)
    init_db(path)
    now = datetime(2026, 12, 10, 16, 1)
    monkeypatch.setattr('metrics.utcnow', lambda: now)
    with closing(connect(path)) as conn, conn:
        assert device_page(conn, '', '', '', 1)['devices'] == []
        assert user_page(conn, '', '', 1)['users'] == []
        for uid in range(1, 23):
            conn.execute("INSERT INTO proxy_users(id,username,display_name,role,encrypted_password,encrypted_token) "
                         "VALUES(?,?,?,'user',X'00',X'00')", (uid, f'user{uid:02}', str(uid)))
        for did in range(1, 25):
            conn.execute("INSERT INTO devices(id,user_id,name,auth_id,encrypted_password,encrypted_token,token_hash) "
                         "VALUES(?,?,?,?,X'00',X'00',?)", (did, min(did, 21), str(did), f'd{did}', str(did)))
        conn.execute("INSERT INTO metric_samples VALUES(1,'2026-12-10 16:01:00','g',1,1)")
        conn.execute('INSERT INTO device_samples SELECT 1,id,id,id,id,id,2*id FROM devices WHERE id<=22')
        conn.execute('INSERT INTO device_samples VALUES(1,23,0,0,0,0,0)')
        conn.execute("INSERT INTO daily_usage VALUES(24,'2020-01-01',999,999,1)")
        statements = []
        conn.set_trace_callback(statements.append)
        page = user_page(conn, '', '', 2)
        assert [u['id'] for u in page['users']] == [21, 22]
        active, empty = page['users']
        assert (active['device_count'], active['total_tx'], active['total_rx']) == (4, 43, 86)
        assert empty['device_count'] == 0 and empty['total_tx'] is None
        assert sum('SUM(s.delta_tx)' in sql for sql in statements) == 1
        statements.clear()
        page = device_page(conn, '', '', '', 2)
        assert page['sample_fresh'] and page['total_devices'] == 24
        assert [(d['id'], d['total_tx'], d['online_now']) for d in page['devices']] == [(i, i, i) for i in (4, 3, 2, 1)]
        assert sum('SUM(' in sql for sql in statements) == 1
        statements.clear()
        data = user_data(conn, active)
        assert data['usage'] == {21: {'tx': 21, 'rx': 42}, 22: {'tx': 22, 'rx': 44},
                                 23: {'tx': 0, 'rx': 0}, 24: {'tx': None, 'rx': None}}
        assert sum('SUM(' in sql for sql in statements) == 1
        monkeypatch.setattr('metrics.utcnow', lambda: now + timedelta(seconds=151))
        assert not device_page(conn, '', '', '', 1)['sample_fresh']


def test_overview_beijing_midnight_separates_today_from_trend(env, monkeypatch):
    d = device(env, user(env)['id'])
    midnight = datetime(2026, 12, 10, 16)
    monkeypatch.setattr('metrics.utcnow', lambda: midnight)
    with closing(connect(env[0].config['DATABASE'])) as conn:
        for minutes, tx in [(-2, 10), (-1, 40), (0, 45)]:
            record_sample(conn, {d['auth_id']: {'tx': tx, 'rx': tx * 2}}, {}, 'g', midnight + timedelta(minutes=minutes))
    for period in ('24h', '7d', '30d'):
        result = env[1].get(f"/api/overview?period={period}&device_id={d['id']}").json['metrics']
        assert (result['tx'], result['rx']) == (5, 10)
        assert [(p['label'][:10], p['tx'], p['rx']) for p in result['points'][-2:]] == [
            ('2026-12-10', 30, 60), ('2026-12-11', 5, 10)]
        assert result['points'][-3]['tx'] is None
    assert 'data-period="24h" data-scope-query=' in env[1].get('/?period=bad').text
