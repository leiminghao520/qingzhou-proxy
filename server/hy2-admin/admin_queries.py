"""管理后台的只读查询，路由负责请求与响应。"""
from metrics import device_usages, latest_sample


def dashboard_data(conn):
    counts = dict(conn.execute('SELECT COUNT(*) total,COALESCE(SUM(enabled),0) enabled FROM proxy_users').fetchone())
    count_devices = conn.execute('SELECT COUNT(*) FROM devices').fetchone()[0]
    users = conn.execute('SELECT u.*,COUNT(d.id) device_count FROM proxy_users u LEFT JOIN devices d ON d.user_id=u.id GROUP BY u.id ORDER BY u.role,u.username LIMIT 8').fetchall()
    recent_audit = conn.execute('SELECT action,target,created_at FROM audit_log ORDER BY id DESC LIMIT 5').fetchall()
    return dict(counts=counts, device_count=count_devices, users=users, recent_audit=recent_audit)


def user_page(conn, q, status, page):
    where = ' WHERE (u.username LIKE ? OR u.display_name LIKE ?)'
    params = ['%'+q+'%']*2
    if status in ('0','1'):
        where += ' AND u.enabled=?'; params.append(int(status))
    total_users = conn.execute('SELECT COUNT(*) FROM proxy_users u'+where, params).fetchone()[0]
    per_page = 20
    total_pages = max(1, (total_users + per_page - 1) // per_page)
    page = min(max(page, 1), total_pages)
    users = conn.execute('SELECT u.* FROM proxy_users u'+where+' ORDER BY u.role,u.username LIMIT ? OFFSET ?',
                         params+[per_page, (page-1)*per_page]).fetchall()
    rows = [dict(u, device_count=0, last_online_at=None, total_tx=None, total_rx=None) for u in users]
    if rows:
        by_user = {u['id']: u for u in rows}
        placeholders = ','.join('?' for _ in rows)
        totals = conn.execute(
            'SELECT user_id, COUNT(*) device_count, MAX(last_online_at) last_online_at, '
            'SUM(tx) total_tx, SUM(rx) total_rx FROM ('
            'SELECT d.user_id, d.last_online_at, SUM(s.delta_tx) tx, SUM(s.delta_rx) rx '
            'FROM devices d LEFT JOIN device_samples s ON s.device_id=d.id '
            f'WHERE d.user_id IN ({placeholders}) GROUP BY d.user_id, d.id) GROUP BY user_id', tuple(by_user))
        for row in totals:
            by_user[row['user_id']].update(row)
    owner_exists = bool(conn.execute("SELECT 1 FROM proxy_users WHERE role='owner'").fetchone())
    return dict(users=rows, q=q, status=status, owner_exists=owner_exists, page=page, total_pages=total_pages, total_users=total_users)


def device_page(conn, q, status, platform, page):
    clauses, params = [], []
    if q:
        clauses.append('(d.name LIKE ? OR d.auth_id LIKE ? OR d.note LIKE ? OR u.username LIKE ? OR u.display_name LIKE ?)')
        params.extend(['%' + q + '%'] * 5)
    if status == 'enabled':
        clauses.append('d.enabled=1 AND u.enabled=1')
    elif status == 'disabled':
        clauses.append('(d.enabled=0 OR u.enabled=0)')
    elif status == 'pending':
        clauses.append('EXISTS(SELECT 1 FROM pending_kicks k WHERE k.auth_id=d.auth_id)')
    if platform:
        clauses.append('d.platform=?')
        params.append(platform)
    where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
    base_from = 'FROM devices d JOIN proxy_users u ON u.id=d.user_id'
    total_devices = conn.execute('SELECT COUNT(*) ' + base_from + where, params).fetchone()[0]
    per_page = 20
    total_pages = max(1, (total_devices + per_page - 1) // per_page)
    page = min(max(page, 1), total_pages)
    latest, fresh = latest_sample(conn)
    rows = conn.execute(
        'SELECT d.*, u.username, u.display_name user_name, u.enabled user_enabled, u.role user_role, '
        'EXISTS(SELECT 1 FROM pending_kicks k WHERE k.auth_id=d.auth_id) pending, '
        'COALESCE(cur.online, 0) online_now ' + base_from +
        ' LEFT JOIN device_samples cur ON cur.device_id=d.id AND cur.sample_id=?'
        + where + ' ORDER BY (d.last_online_at IS NULL), d.last_online_at DESC, d.id DESC LIMIT ? OFFSET ?',
        [latest['id'] if fresh else None] + params + [per_page, (page - 1) * per_page],
    ).fetchall()
    usage = device_usages(conn, (row['id'] for row in rows))
    rows = [dict(row, total_rx=usage[row['id']]['rx'], total_tx=usage[row['id']]['tx']) for row in rows]
    return dict(devices=rows, q=q, status=status, platform=platform, page=page, total_pages=total_pages, total_devices=total_devices, sample_fresh=fresh)


def user_data(conn, user):
    user_id = user['id']
    rows = conn.execute('SELECT d.*,EXISTS(SELECT 1 FROM pending_kicks k WHERE k.auth_id=d.auth_id) pending FROM devices d WHERE user_id=? ORDER BY id',(user_id,)).fetchall()
    usage = device_usages(conn, (row['id'] for row in rows))
    logs = conn.execute('SELECT * FROM audit_log WHERE target=? OR target IN (SELECT auth_id FROM devices WHERE user_id=?) ORDER BY id DESC LIMIT 10',(user['username'],user_id)).fetchall()
    legacy = conn.execute('SELECT COUNT(*) count, MAX(captured_at) last FROM traffic_snapshots WHERE username=?',(user['username'],)).fetchone()
    return dict(devices=rows, usage=usage, entries=logs, legacy=legacy)
