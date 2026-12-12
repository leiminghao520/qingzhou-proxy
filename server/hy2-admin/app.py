import hashlib
import io
import os
import re
import secrets
import sqlite3
from base64 import urlsafe_b64encode
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

import pyotp
import qrcode
from flask import Flask, abort, flash, g, make_response, redirect, render_template, request, send_file, session, url_for

from admin_queries import dashboard_data, device_page, user_data, user_page
from admin_views import bjtime, read_client_cache, tcp_preview, unixtime
from config import (
    DATABASE, ENCRYPTION_KEY, HELPER_PATH, HY2_DOWN_MBPS, HY2_HOP_PORTS, HY2_UP_MBPS,
    LOGIN_LIMIT, LOGIN_WINDOW_SECONDS, PUBLIC_BASE_URL, SECRET_KEY, SERVER_NAME,
    SERVER_PORT, SESSION_COOKIE_SECURE, SHADOWROCKET_TITLE, SITE_LABEL, STATS_SECRET, STATS_URL,
)
from db import audit, connect, init_db, purge_old_data
from devices import create_device, credentials, queue_kick, retry_kicks
from helper import OperationsHelper
from metrics import overview, device_usage
from security import LoginLimiter, PH, csrf_token, login_required, make_fernet, require_csrf, valid_totp
from subscription_options import FORMATS, hy2_tuning
from subscriptions import render_subscription
from vless import node as vless_node, public_settings

PLATFORMS = ('iOS / iPadOS', 'Android', 'macOS', 'Windows', 'Linux', '其他')
CLIENTS = {'qingzhou':'轻舟代理','shadowrocket':'Shadowrocket', 'mihomo':'Clash Verge / Mihomo', 'sing-box':'sing-box',
           'hiddify':'Hiddify', 'nekobox':'NekoBox', 'v2rayn':'v2rayN', 'hy2':'其他 HY2 客户端'}
ACTIONS = {'login':'登录','login_failed':'登录失败','logout':'退出登录','create_user':'创建用户',
           'edit_user':'修改用户','disable_user':'停用用户','enable_user':'启用用户',
           'create_device':'添加设备','edit_device':'修改设备','disable_device':'停用设备',
           'enable_device':'启用设备','rotate_device':'轮换设备凭据','kick_complete':'断开连接完成',
           'change_admin_password':'修改后台密码','operation':'服务操作','create_owner':'创建 owner',
           'sync_vless':'同步 TCP 授权','create_client_pairing':'生成轻舟配对码','revoke_client_access':'撤销轻舟授权'}


def safe_next(value):
    value = value or '/'
    parts = urlsplit(value or '')
    return value if not parts.scheme and not parts.netloc and value.startswith('/') and not value.startswith('//') and '\\' not in value else '/'


def shadowrocket_sub_uri(subscription_url, title):
    """构造 Shadowrocket 订阅导入串，保留完整 Base64 padding 供 iOS 客户端解码并携带分组备注。"""
    encoded_url = urlsafe_b64encode(subscription_url.encode('utf-8')).decode('ascii')
    return f'sub://{encoded_url}?remark={quote(title, safe="")}'


def shadowrocket_import_link(subscription_url, title):
    """生成 Shadowrocket 一键导入 URL Scheme 链接。"""
    return f'shadowrocket://add/{shadowrocket_sub_uri(subscription_url, title)}'


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=SECRET_KEY, DATABASE=DATABASE, ENCRYPTION_KEY=ENCRYPTION_KEY,
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Strict',
        SESSION_COOKIE_SECURE=SESSION_COOKIE_SECURE, PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
        SERVER_NAME_VALUE=SERVER_NAME, SERVER_PORT=SERVER_PORT, PUBLIC_BASE_URL=PUBLIC_BASE_URL.rstrip('/'),
        SHADOWROCKET_TITLE=SHADOWROCKET_TITLE, SITE_LABEL=SITE_LABEL,
        STATS_URL=STATS_URL, STATS_SECRET=STATS_SECRET, HELPER_PATH=HELPER_PATH, MAX_CONTENT_LENGTH=16384)
    app.config.update(test_config or {})
    app.config.setdefault('VLESS_PUBLIC_CONFIG', os.environ.get('HY2_VLESS_PUBLIC_CONFIG'))
    # 启动时校验 HY2 传输调优，配置错误直接拒绝启动，避免下发无效订阅。
    app.config.setdefault('HY2_TUNING', hy2_tuning(HY2_HOP_PORTS, HY2_UP_MBPS, HY2_DOWN_MBPS))
    if not app.config['SECRET_KEY']:
        raise RuntimeError('HY2_SECRET_KEY is required')
    app.fernet = make_fernet(app.config['ENCRYPTION_KEY'])
    init_db(Path(app.config['DATABASE']))
    from client_api import register
    register(app)
    app.login_limiter = LoginLimiter(LOGIN_LIMIT, LOGIN_WINDOW_SECONDS)
    app.operations = OperationsHelper(app.config['HELPER_PATH'], app.config.get('OPERATION_RUNNER'))

    @app.before_request
    def open_db():
        if request.path == "/api/client/v1/speed/upload": request.max_content_length = 8*1024*1024
        g.db = connect(app.config['DATABASE'])
        if session.get('admin') and session.get('must_change') and request.endpoint not in {'security', 'logout', 'static'}:
            return redirect(url_for('security'))

    @app.teardown_request
    def close_db(error=None):
        conn = g.pop('db', None)
        if conn is not None:
            if error is not None:
                conn.rollback()
            conn.close()

    @app.after_request
    def headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        return response

    @app.context_processor
    def inject():
        return dict(
            csrf_token=csrf_token(),
            formats=FORMATS,
            clients=CLIENTS,
            platforms=PLATFORMS,
            actions=ACTIONS,
            vless_enabled=bool(app.config.get('VLESS_PUBLIC_CONFIG')),
            site_label=app.config.get('SITE_LABEL') or app.config['SERVER_NAME_VALUE'],
            hy2_tuning_info=app.config.get('HY2_TUNING'),
        )

    @app.template_filter('bytes')
    def pretty_bytes(value):
        if value is None:
            return '—'
        value = float(value)
        units = ('B', 'KiB', 'MiB', 'GiB', 'TiB')
        index = 0
        while abs(value) >= 1024 and index < len(units)-1:
            value /= 1024
            index += 1
        return f'{value:.1f} {units[index]}'

    app.add_template_filter(bjtime)
    app.add_template_filter(unixtime)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(503)
    def friendly_error(error):
        return render_template('error.html', code=error.code, message={400:'输入不完整或表单已过期，请返回检查。',403:'验证失败或无权执行此操作。',404:'页面或订阅不存在，可能已失效。',413:'提交内容过大。',503:'资料已保存，TCP 授权待同步。请勿重复提交；稍后检查服务状态或重试同步。'}[error.code]), error.code

    def sync_vless():
        try:
            return app.operations.call('sync-vless').get('ok') is True
        except Exception:
            return False

    def save(action, target, metadata=None):
        audit(g.db, session['admin'], action, str(target), metadata)
        g.db.commit()
        if app.config['VLESS_PUBLIC_CONFIG'] and action in {'create_device','disable_device','enable_device','rotate_device','disable_user','enable_user'}:
            if not sync_vless():
                app.logger.error('TCP 设备凭据同步失败；数据库变更已保存')
                abort(503)
            flash('TCP 授权已生效；授权列表变化时会重新加载 TCP 服务，其他 TCP 会话可能需要重连。','info')

    def confirm_owner():
        admin = g.db.execute('SELECT * FROM admins WHERE username=?', (session['admin'],)).fetchone()
        try:
            valid = PH.verify(admin['password_hash'], request.form.get('admin_password', '')) and valid_totp(
                app.fernet.decrypt(admin['totp_secret']).decode(), request.form.get('admin_totp', ''))
        except Exception:
            valid = False
        if not valid:
            abort(403)

    def user_row(uid):
        row = g.db.execute('SELECT * FROM proxy_users WHERE id=?', (uid,)).fetchone()
        if not row:
            abort(404)
        return row

    def device_row(did, uid=None):
        row = g.db.execute('SELECT d.*,u.enabled user_enabled,u.role,u.display_name user_name FROM devices d '
                           'JOIN proxy_users u ON u.id=d.user_id WHERE d.id=?', (did,)).fetchone()
        if not row or (uid is not None and row['user_id'] != uid):
            abort(404)
        return row

    def form_text(key, limit, required=False):
        value = request.form.get(key, '').strip()
        if len(value) > limit or (required and not value):
            abort(400)
        return value

    def device_form():
        name = form_text('name', 80, True)
        platform, client = form_text('platform', 30, True), form_text('client', 30, True)
        if platform not in PLATFORMS or client not in CLIENTS:
            abort(400)
        return name, platform, client, form_text('note', 300)

    def kick_feedback():
        remaining = retry_kicks(g.db, app.config['STATS_URL'], app.config['STATS_SECRET'], app.config.get('KICK_RUNNER'))
        flash('凭据已失效，在线连接断开待重试。' if remaining else '凭据状态已更新，目标设备连接已断开。',
              'warning' if remaining else 'success')

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        destination = safe_next(request.values.get('next', '/'))
        if request.method == 'POST':
            require_csrf()
            if not app.login_limiter.allowed(request.remote_addr or 'unknown'):
                return render_template('login.html', error='尝试过于频繁，请五分钟后重试', next=destination), 429
            username = request.form.get('username', '').strip()
            row = g.db.execute('SELECT * FROM admins WHERE username=?', (username,)).fetchone()
            try:
                valid = row and PH.verify(row['password_hash'], request.form.get('password', '')) and valid_totp(
                    app.fernet.decrypt(row['totp_secret']).decode(), request.form.get('totp', ''))
            except Exception:
                valid = False
            if not valid:
                audit(g.db, 'anonymous', 'login_failed'); g.db.commit()
                return render_template('login.html', error='用户名、密码或动态码错误', next=destination), 401
            session.clear(); session.permanent = True
            session.update(admin=row['username'], must_change=bool(row['must_change_password']))
            csrf_token(); save('login', row['username'])
            return redirect(url_for('security') if session['must_change'] else destination)
        return render_template('login.html', next=destination)

    @app.post('/logout')
    @login_required
    def logout():
        require_csrf(); save('logout', session['admin']); session.clear()
        return redirect(url_for('login'))

    @app.route('/security', methods=['GET', 'POST'])
    @login_required
    def security():
        if request.method == 'POST':
            require_csrf()
            admin = g.db.execute('SELECT * FROM admins WHERE username=?', (session['admin'],)).fetchone()
            try:
                verified = PH.verify(admin['password_hash'], request.form.get('current_password','')) and valid_totp(
                    app.fernet.decrypt(admin['totp_secret']).decode(), request.form.get('totp',''))
            except Exception:
                verified = False
            new = request.form.get('new_password', '')
            if not verified or len(new) < 14:
                return render_template('security.html', error='验证失败，或新密码不足 14 位', must_change=session.get('must_change')), 400
            g.db.execute('UPDATE admins SET password_hash=?,must_change_password=0,updated_at=CURRENT_TIMESTAMP WHERE id=?', (PH.hash(new),admin['id']))
            session['must_change'] = False; save('change_admin_password', session['admin'])
            flash('后台密码已更新', 'success'); return redirect(url_for('dashboard'))
        return render_template('security.html', must_change=session.get('must_change'))

    @app.get('/')
    @login_required
    def dashboard():
        metrics = overview(g.db, request.args.get('period', '24h'))
        return render_template('dashboard.html', metrics=metrics, service=service_status(),
                               **dashboard_data(g.db))

    def service_status():
        try:
            return app.operations.call('status')
        except Exception:
            return {'ok': False, 'error': '暂时无法读取服务状态，请检查后台服务权限。'}

    @app.get('/api/overview')
    @login_required
    def api_overview():
        period = request.args.get('period', '24h')
        raw_uid = request.args.get('user_id', '').strip()
        raw_did = request.args.get('device_id', '').strip()
        user_id = None
        device_id = None
        if raw_uid:
            if not raw_uid.isdigit() or int(raw_uid) <= 0:
                abort(400)
            user_id = int(raw_uid)
            user_row(user_id)
        if raw_did:
            if not raw_did.isdigit() or int(raw_did) <= 0:
                abort(400)
            device_id = int(raw_did)
            device_row(device_id, user_id)
        payload = {'metrics': overview(g.db, period, user_id=user_id, device_id=device_id)}
        if user_id is None and device_id is None:
            payload['service'] = service_status()
        return payload

    @app.route('/users', methods=['GET', 'POST'])
    @login_required
    def users():
        if request.method == 'POST':
            require_csrf()
            username, name = form_text('username',48,True), form_text('display_name',80,True)
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,48}', username):
                abort(400)
            role = request.form.get('role','user')
            if role not in ('owner','user'):
                abort(400)
            password, token, _ = credentials(app.fernet)
            try:
                uid = g.db.execute('INSERT INTO proxy_users(username,display_name,role,note,encrypted_password,encrypted_token) VALUES(?,?,?,?,?,?)',
                                   (username,name,role,form_text('note',300),password,token)).lastrowid
                save('create_user',username)
            except sqlite3.IntegrityError:
                g.db.rollback(); flash('账号已存在，或 owner 已创建。','error'); return redirect(url_for('users'))
            flash('用户已创建，接下来添加实际使用的设备。','success')
            return redirect(url_for('user_detail',user_id=uid))
        q = request.args.get('q','')[:80]
        status = request.args.get('status','')
        return render_template('users.html', **user_page(g.db, q, status, request.args.get('page', 1, type=int)))

    @app.get('/devices')
    @login_required
    def devices_page():
        q = request.args.get('q', '').strip()[:80]
        status = request.args.get('status', '')
        platform = request.args.get('platform', '')
        if platform not in PLATFORMS:
            platform = ''
        return render_template('devices.html', **device_page(g.db, q, status, platform, request.args.get('page', 1, type=int)))

    @app.route('/users/<int:user_id>', methods=['GET','POST'])
    @login_required
    def user_detail(user_id):
        user = user_row(user_id)
        if request.method == 'POST':
            require_csrf(); action = request.form.get('action')
            if action == 'edit':
                g.db.execute('UPDATE proxy_users SET display_name=?,note=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',
                             (form_text('display_name',80,True),form_text('note',300),user_id))
            elif action in ('disable','enable'):
                if user['role'] == 'owner' and action == 'disable':
                    confirm_owner()
                g.db.execute('UPDATE proxy_users SET enabled=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(action=='enable',user_id))
                if action == 'disable':
                    for row in g.db.execute('SELECT auth_id FROM devices WHERE user_id=?',(user_id,)):
                        queue_kick(g.db,row['auth_id'])
            else:
                abort(400)
            save(action+'_user',user['username'])
            if action == 'disable':
                kick_feedback()
            else:
                flash('用户信息已更新','success')
            return redirect(url_for('user_detail',user_id=user_id))
        return render_template('user_detail.html', user=user, metrics=overview(g.db, request.args.get('period', '24h'), user_id=user_id),
                               **user_data(g.db, user))

    @app.post('/users/<int:user_id>/devices')
    @login_required
    def add_device(user_id):
        require_csrf(); user_row(user_id)
        did = create_device(g.db,app.fernet,user_id,*device_form())
        row = device_row(did); save('create_device',row['auth_id'])
        flash('设备已创建，选择客户端后获取专属订阅。','success')
        return redirect(url_for('device_detail',user_id=user_id,device_id=did))

    @app.route('/users/<int:user_id>/devices/<int:device_id>', methods=['GET','POST'])
    @login_required
    def device_detail(user_id,device_id):
        device = device_row(device_id,user_id)
        if request.method == 'POST':
            require_csrf(); action = request.form.get('action')
            if device['role']=='owner' and action in ('disable','rotate'):
                confirm_owner()
            if action == 'edit':
                g.db.execute('UPDATE devices SET name=?,platform=?,client=?,note=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(*device_form(),device_id))
            elif action in ('enable','disable'):
                g.db.execute('UPDATE devices SET enabled=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(action=='enable',device_id))
            elif action=='rotate':
                g.db.execute('UPDATE devices SET encrypted_password=?,encrypted_token=?,token_hash=?,updated_at=CURRENT_TIMESTAMP WHERE id=?',(*credentials(app.fernet),device_id))
            else: abort(400)
            revoke = action in ('disable', 'rotate')
            if revoke:
                # 和设备更新、审计一起提交，避免同步失败或断开重试后旧授权恢复。
                queue_kick(g.db, device['auth_id'])
                g.db.execute('DELETE FROM client_access WHERE device_id=?',(device_id,))
                g.db.execute('DELETE FROM client_pairings WHERE device_id=?',(device_id,))
            save(action+'_device',device['auth_id'])
            if revoke:
                kick_feedback()
            else: flash('设备信息已更新','success')
            return redirect(url_for('device_detail',user_id=user_id,device_id=device_id))
        kind = request.args.get('client',device['client'])
        if kind not in FORMATS: kind='hy2'
        period = request.args.get('period', '24h')
        token = app.fernet.decrypt(device['encrypted_token']).decode()
        link = app.config['PUBLIC_BASE_URL']+'/s/'+token+'/'+FORMATS[kind].filename
        title = app.config['SHADOWROCKET_TITLE']
        import_link = shadowrocket_import_link(link, title) if kind == 'shadowrocket' and title else None
        vless_info = tcp_preview(app.config['VLESS_PUBLIC_CONFIG'], device, app.fernet)
        try:
            client_access_count = g.db.execute('SELECT COUNT(*) FROM client_access WHERE device_id=?', (device_id,)).fetchone()[0]
        except sqlite3.OperationalError:
            client_access_count = 0
        pending = g.db.execute('SELECT 1 FROM pending_kicks WHERE auth_id=?',(device['auth_id'],)).fetchone()
        return render_template('device_detail.html',device=device,kind=kind,link=link,import_link=import_link,
                               shadowrocket_title=title,vless_info=vless_info,client_access_count=client_access_count,pending=pending,
                               metrics=overview(g.db,period=period,device_id=device_id),usage=device_usage(g.db,device_id))

    @app.get('/qr/<int:device_id>/<kind>')
    @login_required
    def qr(device_id,kind):
        device = device_row(device_id)
        if kind not in FORMATS or not device['enabled'] or not device['user_enabled']: abort(404)
        token = app.fernet.decrypt(device['encrypted_token']).decode()
        link = app.config['PUBLIC_BASE_URL']+'/s/'+token+'/'+FORMATS[kind].filename
        title = app.config['SHADOWROCKET_TITLE']
        if kind == 'shadowrocket' and title:
            link = shadowrocket_sub_uri(link, title)
        buf=io.BytesIO(); qrcode.make(link).save(buf,format='PNG'); buf.seek(0)
        return send_file(buf,mimetype='image/png',max_age=0)

    @app.get('/s/<token>/<path:fmt>')
    def public_subscription(token,fmt):
        kind = next((key for key,value in FORMATS.items() if value.filename==fmt),None)
        if kind is None or len(token)>128: abort(404)
        row = g.db.execute('SELECT d.* FROM devices d JOIN proxy_users u ON u.id=d.user_id '
                           'WHERE d.token_hash=? AND d.enabled=1 AND u.enabled=1',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        if not row: abort(404)
        password = app.fernet.decrypt(row['encrypted_password']).decode()
        try:
            settings = public_settings(app.config['VLESS_PUBLIC_CONFIG'])
        except (OSError, ValueError):
            return 'TCP 备用节点资料不可用，暂时无法生成订阅。', 503, {'Content-Type': 'text/plain; charset=utf-8'}
        tcp_node = vless_node(settings, row['auth_id'], password, row['name'])
        body = render_subscription(kind,row['auth_id'],app.config['SERVER_NAME_VALUE'],app.config['SERVER_PORT'],
                                   password,display_name=row['name'],vless=tcp_node,tuning=app.config['HY2_TUNING'])
        response=make_response(body)
        response.headers['Content-Type'] = FORMATS[kind].mime + '; charset=utf-8'
        # 仅返回当前设备留存的已观测用量；缺失采样不补零，也不虚构配额或到期时间。
        usage = device_usage(g.db, row['id'])
        fields = [f'{name}={usage[key]}' for name, key in (('upload', 'tx'), ('download', 'rx'))
                  if usage[key] is not None]
        if fields:
            response.headers['Subscription-Userinfo'] = '; '.join(fields)
        response.headers['Qingzhou-Client-API'] = '/api/client/v1'
        response.headers['X-Robots-Tag']='noindex, nofollow'
        response.headers['Content-Disposition']='attachment; filename="'+fmt+'"'
        return response

    def operations_status():
        service = service_status()
        service['can_sync_vless'] = (
            bool(app.config['VLESS_PUBLIC_CONFIG']) and 'vless' in service and app.operations.can_sync_vless()
        )
        return service

    @app.route('/operations',methods=['GET','POST'])
    @login_required
    def operations():
        if request.method=='POST':
            require_csrf(); operation=request.form.get('operation')
            if operation=='retry-kicks':
                remaining=retry_kicks(g.db,app.config['STATS_URL'],app.config['STATS_SECRET'],app.config.get('KICK_RUNNER'))
                flash('连接断开任务已完成' if not remaining else '仍有连接待断开，将继续自动重试','success' if not remaining else 'warning')
            elif operation=='reload':
                try:
                    result=app.operations.call('reload')
                    if not result.get('ok'): raise RuntimeError()
                    flash('Nginx 校验与重载完成','success')
                except Exception: flash('重载未完成，请检查服务配置。','error')
                save('operation','nginx_reload')
            elif operation=='sync-vless':
                if not app.config['VLESS_PUBLIC_CONFIG']: abort(400)
                if not operations_status()['can_sync_vless']: abort(403)
                synced = sync_vless()
                if synced:
                    flash('TCP 授权列表已同步到 VLESS 服务','success')
                else:
                    flash('TCP 授权同步未完成，请检查 VLESS 服务状态。','error')
                save('sync_vless', 'qz-vless', 'success' if synced else 'failed')
            else: abort(400)
            return redirect(url_for('operations'))
        pending=g.db.execute('SELECT k.*,d.name FROM pending_kicks k JOIN devices d ON d.auth_id=k.auth_id ORDER BY k.created_at').fetchall()
        cache=read_client_cache(g.db, app.config.get('CLIENT_BACKUP_DIR'))
        return render_template('operations.html',service=operations_status(),pending=pending,cache=cache)

    @app.get('/audit')
    @login_required
    def audit_page():
        clauses,params=[],[]
        action_val=request.args.get('action','')[:80]
        if action_val:
            clauses.append('action=?'); params.append(action_val)
        target_val=request.args.get('target','').strip()[:80]
        if target_val:
            clauses.append('LOWER(target) LIKE LOWER(?)'); params.append('%'+target_val+'%')
        for key,operator in (('start','>='),('end','<')):
            value=request.args.get(key,'')
            if value:
                try: date=datetime.strptime(value,'%Y-%m-%d')-timedelta(hours=8)
                except ValueError: abort(400)
                if key=='end': date+=timedelta(days=1)
                clauses.append('created_at'+operator+'?'); params.append(date.strftime('%Y-%m-%d %H:%M:%S'))
        where=' WHERE '+' AND '.join(clauses) if clauses else ''
        total=g.db.execute('SELECT COUNT(*) FROM audit_log'+where,params).fetchone()[0]
        pages=max(1,(total+29)//30)
        page=max(1,min(request.args.get('page',1,type=int),pages))
        entries=g.db.execute('SELECT * FROM audit_log'+where+' ORDER BY id DESC LIMIT 30 OFFSET ?',params+[(page-1)*30]).fetchall()
        return render_template('audit.html',entries=entries,page=page,pages=pages,total=total)

    @app.cli.command('bootstrap')
    def bootstrap():
        password=os.environ.get('HY2_ADMIN_PASSWORD') or secrets.token_urlsafe(24)
        username=os.environ.get('HY2_ADMIN_USERNAME','admin'); secret=pyotp.random_base32()
        conn=connect(app.config['DATABASE'])
        try:
            with conn:
                conn.execute('INSERT INTO admins(username,password_hash,totp_secret) VALUES(?,?,?)',(username,PH.hash(password),app.fernet.encrypt(secret.encode())))
        finally: conn.close()
        print(f'USERNAME={username}\nPASSWORD={password}\nTOTP_URI={pyotp.TOTP(secret).provisioning_uri(username,issuer_name="HY2 Admin")}')

    @app.cli.command('purge-old-data')
    def purge():
        conn=connect(app.config['DATABASE'])
        try:
            with conn: purge_old_data(conn,180)
        finally: conn.close()

    return app
