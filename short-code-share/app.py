"""小茶灵工具集 V1。本机测试服务；复用 FileCodeBox 的安全及存储组件。"""
import asyncio
import hashlib
import io
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import time
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE / 'vendor' / 'filecodebox'))
from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from datetime import datetime, timedelta, timezone
from pydantic import BaseModel, Field, field_validator
from core.utils import hash_password, verify_password, sanitize_filename
from core.settings import settings
from core.storage import SystemFileStorage, StoredFile, build_attachment_headers
from core.errors import StorageError
from apps.base.file_validation import validate_header_bytes, detect_file_kind
from database import Database, OFFICIAL, DAY, MB, uid, status

ALLOWED = ['.txt', '.md', '.csv', '.json', '.pdf', '.png', '.jpg', '.jpeg', '.gif', '.webp',
           '.zip', '.docx', '.xlsx', '.pptx']
settings.allowed_file_types = ALLOWED
MAX_FILE = 10 * MB
DISCLOSURE = '平台管理员可审核原始文件、文字与链接，包括设置了访问密码的资源；管理员访问留有审计日志。五位暗号是地址，不是安全密码。'
NAV_CATEGORIES = ('工具','教程','项目','网站','其他')
AD_CATEGORIES = ('品牌','合作','广告')


class TitledInput(BaseModel):
    title: str = Field(min_length=1, max_length=150)

    @field_validator('title')
    @classmethod
    def strip_title(cls, value):
        if not value.strip():
            raise ValueError('标题不能只有空格')
        return value.strip()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def require(ok, message, code=400):
    if not ok:
        raise HTTPException(code, message)


class AuthInput(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=10, max_length=128)
    challenge_id: str = Field(max_length=64)
    answer: str = Field(max_length=12)


class SpaceInput(TitledInput):
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default='', max_length=20000)
    password: str | None = Field(default=None, max_length=128)
    avatar_resource_id: str | None = Field(default=None, max_length=64)
    background_resource_id: str | None = Field(default=None, max_length=64)
    page_theme: str = 'white'
    background_style: str = 'plain'


class ResourceInput(TitledInput):
    kind: str
    body: str = Field(default='', max_length=100000)
    url: str = Field(default='', max_length=2000)
    category: str = Field(default='', max_length=32)


class ResourceOrderInput(BaseModel):
    ids: list[str] = Field(max_length=2000)


class SubmissionInput(ResourceInput):
    pass


class PasswordInput(BaseModel):
    password: str = Field(max_length=128)


class ClaimInput(PasswordInput):
    code: int = Field(ge=10000, le=99999)


class OutcomeInput(BaseModel):
    outcome: str


class ReportInput(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)
    resource_id: str | None = None
    challenge_id: str
    answer: str


class MarketInput(PasswordInput):
    kind: str
    code: int | None = Field(default=None, ge=10000, le=99999)
    body: str = Field(min_length=5, max_length=3000)


class AdminResourceInput(BaseModel):
    action: str
    reason: str = Field(min_length=2, max_length=1000)


class AdminSpaceInput(BaseModel):
    action: str
    reason: str = Field(min_length=2, max_length=1000)
    days: int = Field(default=30, ge=1, le=3650)
    quota_mb: int = Field(default=50, ge=1, le=10240)
    username: str = ''
    password: str = ''


class ConfigInput(BaseModel):
    budget_mb: int = Field(ge=10, le=1048576)
    uploads_paused: bool
    warning_percent: int = Field(default=90, ge=50, le=99)


class UserStateInput(BaseModel):
    disabled: bool
    reason: str = Field(min_length=2, max_length=1000)


class ReviewInput(BaseModel):
    state: str
    reason: str = Field(min_length=2, max_length=1000)


class BodyLimit:
    """在 multipart 解析前限制实际字节数，包括没有 Content-Length 的请求。"""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['method'] not in ('POST', 'PUT', 'PATCH'):
            return await self.app(scope, receive, send)
        limit = MAX_FILE + 128 * 1024 if scope['path'].endswith('/files') else 256 * 1024
        body = bytearray()
        while True:
            event = await receive()
            if event['type'] == 'http.disconnect':
                return
            body.extend(event.get('body', b''))
            if len(body) > limit:
                response = JSONResponse({'detail': '请求过大；单文件上限 10 MB' if scope['path'].endswith('/files') else '文字或请求内容过大，请缩短内容'}, status_code=413)
                return await response(scope, receive, send)
            if not event.get('more_body'):
                break
        sent = False
        async def bounded_receive():
            nonlocal sent
            if not sent:
                sent = True
                return {'type': 'http.request', 'body': bytes(body), 'more_body': False}
            return await receive()
        await self.app(scope, bounded_receive, send)


def create_app(data_dir=None, mode=None):
    mode = mode or os.getenv('XCT_MODE', 'local-test')
    require(mode in ('local-test', 'production'), '未知运行环境')
    data = Path(data_dir or os.getenv('XCT_DATA', str(BASE / 'data' / mode))).resolve()
    # 不允许测试与生产共用目录；环境标记不会自动被覆盖。
    data.mkdir(parents=True, exist_ok=True)
    marker = data / 'environment.json'
    if marker.exists():
        require(json.loads(marker.read_text('utf-8'))['mode'] == mode, '测试与生产数据目录不能混用')
    else:
        if (data/'xiaochaling.sqlite3').exists():
            raise ValueError('已有数据库缺少环境标记，请从备份恢复 environment.json 后再启动，不能猜测数据所属环境')
        marker.write_text(json.dumps({'mode': mode, 'instance': uid()}), encoding='utf-8')
    environment = json.loads(marker.read_text('utf-8'))
    if 'instance' not in environment:
        environment['instance'] = uid()
        marker.write_text(json.dumps(environment), encoding='utf-8')
    database_file=data/'xiaochaling.sqlite3'
    if database_file.exists():
        with sqlite3.connect(database_file.as_uri()+'?mode=ro',uri=True) as check:
            table=check.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='config'").fetchone()
            persisted=check.execute("SELECT value FROM config WHERE key='environment_mode'").fetchone() if table else None
            require(not persisted or json.loads(persisted[0])==mode, '数据库环境与标记不一致，禁止混用')
    db = Database(data / 'xiaochaling.sqlite3')
    with db.transaction() as conn:
        conn.execute("INSERT OR IGNORE INTO config(key,value) VALUES ('environment_mode',?)",(json.dumps(mode),))
    store = SystemFileStorage()
    store.root_path = data / 'uploads'
    store.root_path.mkdir(exist_ok=True)
    app = FastAPI(title='小茶灵工具集', docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db, app.state.store, app.state.mode = db, store, mode
    session_cookie='xct_session_'+environment['instance'][:16]
    app.state.session_cookie_name=session_cookie
    app.add_middleware(BodyLimit)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1','localhost','[::1]','testserver'])

    def now():
        return int(time.time())

    def ip(req):
        return req.client.host if req.client else 'unknown'

    def audit(conn, req, user, action, target, detail=''):
        conn.execute('INSERT INTO audit(actor,action,target,detail,ip,created) VALUES (?,?,?,?,?,?)',
                     (user['id'], action, str(target), str(detail)[:4000], ip(req), now()))

    def limit(req, kind, maximum, seconds, actor=''):
        key = f'{kind}:{actor or ip(req)}'
        blocked = False
        with db.transaction() as conn:
            conn.execute('DELETE FROM limits WHERE start<?', (now() - DAY,))
            record = conn.execute('SELECT * FROM limits WHERE key=?', (key,)).fetchone()
            if not record or record['start'] + seconds <= now():
                conn.execute('INSERT OR REPLACE INTO limits VALUES (?,?,1)', (key, now()))
            elif record['count'] >= maximum:
                blocked = True
                conn.execute('INSERT INTO security_events(kind,actor,ip,created) VALUES (?,?,?,?)',
                             (kind, actor, ip(req), now()))
            else:
                conn.execute('UPDATE limits SET count=count+1 WHERE key=?', (key,))
        require(not blocked, '操作过于频繁，请稍后再试', 429)

    def user(req, required=True):
        token = req.cookies.get(session_cookie, '') or req.cookies.get('xct_session','')
        result = db.one('SELECT u.*,s.csrf,s.expires AS session_expires FROM sessions s JOIN users u ON u.id=s.user_id WHERE token_hash=? AND expires>?',
                        (digest(token), now())) if token else None
        if result and result['disabled']:
            result = None
        if required:
            require(result, '请先登录', 401)
        if result and req.method in ('POST', 'PUT', 'DELETE', 'PATCH'):
            require(secrets.compare_digest(req.headers.get('x-csrf-token', ''), result['csrf']), '登录验证已失效，请刷新页面', 403)
        return result

    def admin(req):
        result = user(req)
        require(result['admin'], '仅管理员可操作', 403)
        return result

    def space_of(code, conn=None):
        require(10000 <= code <= 99999, '请输入 10000 至 99999 的五位暗号')
        row = conn.execute('SELECT * FROM spaces WHERE code=?', (code,)).fetchone() if conn else db.one('SELECT * FROM spaces WHERE code=?', (code,))
        require(row, '这个暗号还没有车位', 404)
        return dict(row)

    def owns(actor, space):
        return actor and (actor['admin'] or actor['id'] == space['owner_id'])

    def owned(req, code):
        actor = user(req)
        space = space_of(code)
        require(owns(actor, space), '只能管理自己的车位', 403)
        return actor, space

    def read_access(req, space, actor=None):
        if owns(actor, space):
            return True
        require(space['enabled'], '该车位正在等待管理员开通', 404)
        if space['owner_id']:
            owner = db.one('SELECT disabled FROM users WHERE id=?', (space['owner_id'],))
            require(owner and not owner['disabled'], '该车位暂不可访问', 403)
        require(status(space) != 'frozen', '车位已冻结，车位主续期后可恢复访问', 423)
        if space['password_hash']:
            token = req.cookies.get(f"xct_grant_{environment['instance'][:16]}_{space['code']}", '') or req.cookies.get(f"xct_grant_{space['code']}", '')
            grant = db.one('SELECT * FROM grants WHERE token_hash=? AND space_id=? AND ip=? AND expires>?',
                           (digest(token), space['id'], ip(req), now())) if token else None
            require(grant, '该车位需要额外访问密码', 401)
        return True

    def public_space(space):
        return {k: v for k, v in space.items() if k != 'password_hash'} | {
            'status': status(space), 'private': bool(space['password_hash']), 'share_path': f"/p/{space['code']}"}

    def public_resource(row):
        return {k: v for k, v in row.items() if k not in ('blob', 'sha256','created_owner_id')} | {'download_url': f"/api/resources/{row['id']}/download" if row['kind'] == 'file' else ''}

    def used(conn, space_id=None):
        sql = "SELECT COALESCE(SUM(size),0) AS n FROM resources WHERE status!='deleted'"
        row = conn.execute(sql + (' AND space_id=?' if space_id else ''), (space_id,) if space_id else ()).fetchone()
        return row['n']

    def next_order(conn, space_id):
        return conn.execute('SELECT COALESCE(MIN(sort_order),0)-1 AS n FROM resources WHERE space_id=?', (space_id,)).fetchone()['n']

    def clear_image_refs(conn, rid):
        conn.execute('UPDATE spaces SET avatar_resource_id=NULL WHERE avatar_resource_id=?', (rid,))
        conn.execute('UPDATE spaces SET background_resource_id=NULL WHERE background_resource_id=?', (rid,))

    def image_url(space, rid, owner):
        if not rid:
            return ''
        image = db.one("SELECT id,status FROM resources WHERE id=? AND space_id=? AND kind='file' AND status!='deleted'",
                       (rid, space['id']))
        return f"/api/resources/{rid}/preview" if image and (owner or image['status']=='approved') else ''

    def upload_allowed(conn, space, size=0):
        require(status(space) == 'active', '仅有效车位可新增资源；宽限期或冻结车位请先续期', 423)
        config = {r['key']: json.loads(r['value']) for r in conn.execute('SELECT * FROM config')}
        require(not config['uploads_paused'], '管理员已暂停全站新增资源', 503)
        require(used(conn, space['id']) + size <= space['quota'], '车位存储空间不足', 413)
        ceiling = config['budget'] * config['warning_percent'] // 100
        require(not size or used(conn) + size <= ceiling, '全站存储已接近预算，暂停新增文件，请联系管理员', 507)

    def challenge(req, challenge_id, answer):
        with db.transaction() as conn:
            row = conn.execute('SELECT * FROM challenges WHERE id=?', (challenge_id,)).fetchone()
            conn.execute('DELETE FROM challenges WHERE id=? OR expires<?', (challenge_id, now()))
            valid = row and row['expires'] > now() and row['ip'] == ip(req) and secrets.compare_digest(row['answer_hash'], digest(answer.strip()))
        require(valid, '验证码错误或已过期，请换一道题', 400)

    def login_response(actor):
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with db.transaction() as conn:
            conn.execute('DELETE FROM sessions WHERE expires<?', (now(),))
            conn.execute('INSERT INTO sessions VALUES (?,?,?,?)', (digest(token), actor['id'], csrf, now() + 7 * DAY))
        response = JSONResponse({'user': {'id': actor['id'], 'username': actor['username'], 'admin': bool(actor['admin'])}, 'csrf': csrf})
        response.set_cookie(session_cookie, token, max_age=7 * DAY, httponly=True, secure=mode == 'production', samesite='strict')
        response.delete_cookie('xct_session')
        return response

    @app.middleware('http')
    async def security_headers(req, call_next):
        if req.method in ('POST', 'PUT', 'DELETE', 'PATCH'):
            origin = req.headers.get('origin')
            if origin and origin != f'{req.url.scheme}://{req.url.netloc}':
                return JSONResponse({'detail': '不接受跨站操作'}, status_code=403)
        response = await call_next(req)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        if req.url.path.startswith('/api'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(RequestValidationError)
    async def bad_input(req, exc):
        return JSONResponse({'detail': '输入格式不正确，请检查必填内容和长度'}, status_code=422)

    @app.exception_handler(StorageError)
    async def storage_error(req, exc):
        return JSONResponse({'detail': exc.detail}, status_code=exc.status_code)

    @app.get('/api/status')
    def runtime_status():
        return {'initialized': bool(db.one('SELECT id FROM users WHERE admin=1')), 'mode': mode, 'instance': environment['instance'], 'disclosure': DISCLOSURE}

    @app.post('/api/local-stop')
    def local_stop(req: Request):
        token = os.getenv('XCT_STOP_TOKEN', '')
        require(mode == 'local-test' and ip(req) in ('127.0.0.1','::1') and token and
                secrets.compare_digest(req.headers.get('x-xct-stop',''), token), '不允许关闭服务', 403)
        require(hasattr(app.state, 'server'), '当前服务不是一键启动实例', 409)
        app.state.server.should_exit = True
        return {'ok': True}

    @app.get('/api/challenge')
    def captcha(req: Request):
        limit(req, 'challenge', 40, 60)
        a, b = secrets.randbelow(20) + 1, secrets.randbelow(20) + 1
        cid = uid()
        with db.transaction() as conn:
            conn.execute('DELETE FROM challenges WHERE expires<?', (now(),))
            conn.execute('INSERT INTO challenges VALUES (?,?,?,?)', (cid, digest(str(a+b)), ip(req), now()+300))
        return {'id': cid, 'question': f'{a} + {b} = ?'}

    @app.post('/api/setup')
    def setup(req: Request, body: AuthInput):
        require(ip(req) in ('127.0.0.1', '::1', 'testclient'), '首次管理员设置只能在本机完成', 403)
        limit(req, 'setup', 5, 900)
        challenge(req, body.challenge_id, body.answer)
        require(re.fullmatch(r'[\w\u4e00-\u9fff-]{3,32}', body.username), '账号应为 3 至 32 位中文、字母、数字或下划线')
        actor = {'id': uid(), 'username': body.username, 'admin': 1}
        with db.transaction() as conn:
            require(not conn.execute('SELECT id FROM users WHERE admin=1').fetchone(), '管理员已设置', 409)
            conn.execute('INSERT INTO users(id,username,password_hash,admin,created) VALUES (?,?,?,1,?)',
                         (actor['id'], actor['username'], hash_password(body.password), now()))
            audit(conn, req, actor, '初始化管理员', actor['id'])
        return login_response(actor)

    @app.post('/api/auth/register')
    def register(req: Request, body: AuthInput):
        require(db.one('SELECT id FROM users WHERE admin=1'), '请先完成管理员初始化', 428)
        limit(req, 'register', 5, 3600)
        challenge(req, body.challenge_id, body.answer)
        require(re.fullmatch(r'[\w\u4e00-\u9fff-]{3,32}', body.username), '账号格式不正确')
        actor = {'id': uid(), 'username': body.username, 'admin': 0}
        try:
            with db.transaction() as conn:
                conn.execute('INSERT INTO users(id,username,password_hash,created) VALUES (?,?,?,?)',
                             (actor['id'], actor['username'], hash_password(body.password), now()))
        except sqlite3.IntegrityError:
            raise HTTPException(409, '账号已被注册')
        return login_response(actor)

    @app.post('/api/auth/login')
    def login(req: Request, body: AuthInput):
        limit(req, 'login-ip', 10, 900)
        limit(req, 'login-user', 10, 900, body.username.casefold())
        challenge(req, body.challenge_id, body.answer)
        actor = db.one('SELECT * FROM users WHERE username=?', (body.username,))
        # 即使账号不存在也完成相同的密码哈希计算，减少时序枚举。
        valid = verify_password(body.password, actor['password_hash'] if actor else dummy_password_hash)
        require(actor and valid and not actor['disabled'], '账号或密码不正确，或账号已被停用', 401)
        return login_response(actor)

    dummy_password_hash = hash_password(secrets.token_urlsafe(24))

    @app.get('/api/auth/me')
    def me(req: Request):
        actor = user(req, False)
        response=JSONResponse({'user': {'id': actor['id'], 'username': actor['username'], 'admin': bool(actor['admin'])} if actor else None, 'csrf': actor['csrf'] if actor else ''})
        # 旧版有效会话平滑转到实例专属 Cookie，账号和有效期不变。
        if actor and not req.cookies.get(session_cookie) and req.cookies.get('xct_session'):
            response.set_cookie(session_cookie,req.cookies['xct_session'],max_age=max(1,actor['session_expires']-now()),
                                httponly=True,secure=mode=='production',samesite='strict')
            response.delete_cookie('xct_session')
        return response

    @app.post('/api/auth/logout')
    def logout(req: Request):
        user(req)
        with db.transaction() as conn:
            token=req.cookies.get(session_cookie,'') or req.cookies.get('xct_session','')
            conn.execute('DELETE FROM sessions WHERE token_hash=?', (digest(token),))
        response = JSONResponse({'ok': True})
        response.delete_cookie('xct_session')
        response.delete_cookie(session_cookie)
        return response

    @app.get('/api/my/spaces')
    def my_spaces(req: Request):
        actor = user(req)
        rows = db.all('SELECT s.*,COALESCE((SELECT SUM(size) FROM resources WHERE space_id=s.id AND status!=?),0) AS used FROM spaces s WHERE owner_id=? ORDER BY created',
                      ('deleted', actor['id']))
        return [public_space(r) for r in rows]

    @app.get('/api/my/uploads')
    def my_uploads(req: Request):
        actor = user(req)
        return [public_resource(r) for r in db.all('SELECT r.*,s.code FROM resources r JOIN spaces s ON s.id=r.space_id WHERE r.created_owner_id=? ORDER BY r.created DESC LIMIT 500', (actor['id'],))]

    @app.post('/api/spaces/claim/free')
    def claim_free(req: Request):
        actor = user(req)
        with db.transaction() as conn:
            old = conn.execute("SELECT * FROM spaces WHERE owner_id=? AND kind='monthly'", (actor['id'],)).fetchone()
            if old:
                return public_space(dict(old))
            taken = {r['code'] for r in conn.execute('SELECT code FROM spaces')}
            require(len(taken) < 90000, '号码已用完，请联系管理员', 409)
            start = secrets.randbelow(90000)
            code = next(10000+(start+i)%90000 for i in range(90000) if 10000+(start+i)%90000 not in taken)
            conn.execute("INSERT INTO spaces(id,code,owner_id,kind,title,expires,created) VALUES (?,?,?,'monthly',?,?,?)",
                         (uid(), code, actor['id'], actor['username'] + '的资源车位', now()+30*DAY, now()))
            return public_space(space_of(code, conn))

    @app.post('/api/spaces/claim/permanent')
    def claim_permanent(req: Request, body: ClaimInput):
        actor = user(req)
        require(verify_password(body.password, actor['password_hash']), '请使用登录密码验证账号归属', 403)
        require(body.code not in OFFICIAL, '官方号码永久保留，不能认领', 409)
        with db.transaction() as conn:
            require(not conn.execute("SELECT id FROM spaces WHERE owner_id=? AND enabled=0", (actor['id'],)).fetchone(), '已有待处理的永久车位申请', 409)
            require(not conn.execute('SELECT id FROM spaces WHERE code=?', (body.code,)).fetchone(), '号码已被占用', 409)
            conn.execute("INSERT INTO spaces(id,code,owner_id,kind,title,enabled,created) VALUES (?,?,?,'permanent',?,0,?)",
                         (uid(), body.code, actor['id'], actor['username']+'的永久车位', now()))
            return public_space(space_of(body.code, conn))

    @app.get('/api/spaces/{code}')
    def get_space(code: int, req: Request):
        limit(req, 'lookup-ip', 30, 60)
        actor = user(req, False)
        if actor:
            limit(req, 'lookup-user', 120, 3600, actor['id'])
        space = space_of(code)
        read_access(req, space, actor)
        owner = owns(actor, space)
        if actor and actor['admin']:
            with db.transaction() as conn:
                audit(conn, req, actor, '审核查看车位', code)
        rows = db.all("SELECT * FROM resources WHERE space_id=? AND status!='deleted'" + ('' if owner else " AND status='approved'") + ' ORDER BY sort_order,created DESC,id', (space['id'],))
        result = public_space(space)
        if not owner:
            result.pop('owner_id', None)
        result.update(resources=[public_resource(r) for r in rows], can_edit=bool(owner), used=sum(r['size'] for r in rows))
        result['avatar_url'] = image_url(space, space['avatar_resource_id'], owner)
        result['background_url'] = image_url(space, space['background_resource_id'], owner)
        if code == 10000:
            result['navigation_categories'] = list(NAV_CATEGORIES)
        if code == 88888:
            result['market'] = db.all("SELECT m.id,m.code,m.kind,m.body,m.created,u.username FROM market m JOIN users u ON u.id=m.user_id WHERE m.state='approved' AND u.disabled=0 ORDER BY m.created DESC LIMIT 200")
        return result

    @app.post('/api/spaces/{code}/unlock')
    def unlock(code: int, req: Request, body: PasswordInput):
        limit(req, 'unlock-ip', 20, 900)
        limit(req, 'unlock-space', 5, 900, f'{ip(req)}:{code}')
        space = space_of(code)
        require(verify_password(body.password, space['password_hash']), '访问密码不正确', 403)
        token = secrets.token_urlsafe(32)
        with db.transaction() as conn:
            conn.execute('DELETE FROM grants WHERE expires<?', (now(),))
            conn.execute('INSERT INTO grants VALUES (?,?,?,?)', (digest(token), space['id'], ip(req), now()+3600))
        response = JSONResponse({'ok': True})
        response.set_cookie(f"xct_grant_{environment['instance'][:16]}_{code}", token, max_age=3600, httponly=True, secure=mode=='production', samesite='strict')
        return response

    @app.put('/api/spaces/{code}')
    def edit_space(code: int, req: Request, body: SpaceInput):
        actor, space = owned(req, code)
        require(not body.password or len(body.password) >= 6, '访问密码至少 6 位')
        require(space['kind'] != 'official' or not body.password, '官方公共车位必须公开')
        password = space['password_hash'] if body.password is None else hash_password(body.password) if body.password else ''
        with db.transaction() as conn:
            current = space_of(code, conn)
            require(owns(actor, current), '车位归属已改变，请刷新页面', 403)
            values = {field: getattr(body, field) if field in body.model_fields_set else current[field]
                      for field in ('avatar_resource_id','background_resource_id','page_theme','background_style')}
            require(values['page_theme'] in ('white','wood'), '请选择白色或木盒主题')
            require(values['background_style'] in ('plain','mist','tea','sand'), '背景样式不正确')
            for name in ('avatar_resource_id','background_resource_id'):
                rid = values[name]
                if rid:
                    image = conn.execute("SELECT * FROM resources WHERE id=? AND space_id=? AND kind='file' AND status!='deleted'", (rid, current['id'])).fetchone()
                    require(image and Path(image['filename']).suffix.lower() in ('.png','.jpg','.jpeg','.gif','.webp'),
                            '头像或背景必须选择本车位已上传的图片', 400)
            password = current['password_hash'] if body.password is None else password
            conn.execute('UPDATE spaces SET title=?,description=?,password_hash=?,avatar_resource_id=?,background_resource_id=?,page_theme=?,background_style=? WHERE id=?',
                         (body.title, body.description, password, *values.values(), current['id']))
            if password != current['password_hash']:
                conn.execute('DELETE FROM grants WHERE space_id=?', (space['id'],))
            if actor['admin']:
                audit(conn, req, actor, '编辑车位主页', code)
        return {'ok': True}

    @app.put('/api/spaces/{code}/resource-order')
    def order_resources(code: int, req: Request, body: ResourceOrderInput):
        actor, space = owned(req, code)
        require(len(body.ids)==len(set(body.ids)), '排序列表有重复资源')
        with db.transaction() as conn:
            current = space_of(code, conn)
            require(owns(actor, current), '车位归属已改变', 403)
            ids = {r['id'] for r in conn.execute("SELECT id FROM resources WHERE space_id=? AND status!='deleted'", (space['id'],))}
            require(set(body.ids)==ids, '资源列表已改变或包含其他车位资源，请刷新后重试', 409)
            for position, rid in enumerate(body.ids):
                conn.execute('UPDATE resources SET sort_order=? WHERE id=? AND space_id=?', (position,rid,space['id']))
            if actor['admin']:
                audit(conn, req, actor, '调整主页内容顺序', code)
        return {'ok': True}

    def validate_resource(body):
        require(body.title.strip(), '请输入资源标题')
        require(body.kind in ('text', 'link'), '请选择文字教程或网址')
        if body.kind == 'link':
            try:
                url = urlsplit(body.url)
            except ValueError:
                raise HTTPException(400,'网址格式不正确')
            require(url.scheme in ('https', 'http') and url.hostname and not url.username and not re.search(r'[\x00-\x20<>"]', body.url), '只支持完整 http 或 https 网址')
        else:
            require(body.body.strip(), '请输入教程内容')

    def category_of(code, body):
        if code==10000:
            value=body.category or ('教程' if body.kind=='text' else '工具')
            require(value in NAV_CATEGORIES, '请选择工具箱分类')
            return value
        if code==66666:
            value=body.category or '合作'
            require(value in AD_CATEGORIES, '请选择品牌合作分类')
            return value
        return ''

    @app.post('/api/spaces/{code}/resources')
    def add_resource(code: int, req: Request, body: ResourceInput):
        actor, space = owned(req, code)
        limit(req, 'resource-user', 30, 3600, actor['id'])
        validate_resource(body)
        rid = uid()
        with db.transaction() as conn:
            current = space_of(code, conn)
            require(owns(actor, current), '车位归属已改变，请刷新页面', 403)
            upload_allowed(conn, current)
            conn.execute('INSERT INTO resources(id,space_id,kind,title,body,url,status,created,sort_order,category,created_owner_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                         (rid, space['id'], body.kind, body.title, body.body, body.url, 'approved' if actor['admin'] else 'pending', now(),
                          next_order(conn,space['id']),category_of(code,body),current['owner_id']))
            if actor['admin']:
                audit(conn, req, actor, '发布官方或管理资源', rid)
        return {'id': rid}

    @app.post('/api/spaces/{code}/files')
    def upload(code: int, req: Request, file: UploadFile = File(...), title: str = Form('')):
        actor, space = owned(req, code)
        limit(req, 'upload-user', 20, 3600, actor['id'])
        limit(req, 'upload-ip', 40, 3600)
        filename = asyncio.run(sanitize_filename(file.filename or ''))
        require(len(title) <= 150, '标题最长 150 字')
        payload = file.file.read(MAX_FILE+1)
        file.file.close()
        require(0 < len(payload) <= MAX_FILE, '文件不能为空，单文件最大 10 MB', 413)
        extension = Path(filename).suffix.lower()
        require(extension in ALLOWED, '禁止视频、可执行文件、脚本及高风险类型', 403)
        validate_header_bytes(filename, file.content_type, payload[:64])
        detected = detect_file_kind(payload[:64])
        require(not detected or extension in detected.extensions, '文件类型与内容不匹配', 403)
        if extension in ('.txt', '.md', '.csv', '.json'):
            try:
                text = payload.decode('utf-8-sig')
            except UnicodeDecodeError:
                raise HTTPException(403, '文字文件请使用 UTF-8 编码')
            require('\x00' not in text and not payload.startswith((b'MZ', b'\x7fELF')), '禁止伪装的二进制文件', 403)
        if extension in ('.zip', '.docx', '.xlsx', '.pptx'):
            try:
                with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                    require(len(archive.infolist()) <= 500, '压缩包文件过多', 403)
                    require(sum(i.file_size for i in archive.infolist()) <= 100*MB, '压缩包解压大小过大', 403)
                    for item in archive.infolist():
                        name = item.filename.replace('\\', '/')
                        require(not name.startswith('/') and '..' not in name.split('/') and not re.match(r'^[A-Za-z]:', name), '压缩包包含危险路径', 403)
                        require(not (item.flag_bits & 1), '不接受加密压缩包，管理员需要审核原始内容', 403)
                        require(not name.lower().endswith(('.exe','.dll','.sys','.msi','.lnk','.reg','.bat','.cmd','.ps1','.js','.vbs','.hta','.scr','.com','.apk','.jar','.sh','.py','.php','.rb','.pl','.html','.htm','.svg','.webm','.flv','.mpeg','.m4v','.mp4','.mov','.avi','.mkv','.wmv','.xlsm','.docm','.pptm','.zip','.rar','.7z')), '压缩包含有高风险、视频或嵌套压缩文件', 403)
            except (zipfile.BadZipFile, RuntimeError):
                raise HTTPException(403, '压缩文件损坏或无法审核')
        rid, blob = uid(), 'objects/'+uid()
        # 持有同一个 SQLite 写事务，保证并发上传不能越过车位或全站预算。
        with db.transaction() as conn:
            current = space_of(code, conn)
            require(owns(actor, current), '车位归属已改变，请刷新页面', 403)
            upload_allowed(conn, current, len(payload))
            try:
                asyncio.run(store.save_file(io.BytesIO(payload), blob, file.content_type))
                conn.execute('INSERT INTO resources(id,space_id,kind,title,filename,mime,size,blob,sha256,status,created,sort_order,created_owner_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                             (rid, space['id'], 'file', title.strip() or filename, filename, file.content_type or '', len(payload), blob,
                              hashlib.sha256(payload).hexdigest(), 'pending', now(), next_order(conn,space['id']),current['owner_id']))
                if actor['admin']:
                    audit(conn, req, actor, '上传待审核文件', rid)
            except Exception:
                store._resolve_safe_path(blob).unlink(missing_ok=True)
                raise
        return {'id': rid, 'status': 'pending', 'message': '文件已隔离，待管理员审核'}

    @app.put('/api/resources/{rid}')
    def edit_resource(rid: str, req: Request, body: ResourceInput):
        actor = user(req)
        row = db.one("SELECT * FROM resources WHERE id=? AND status!='deleted'", (rid,))
        require(row, '资源不存在', 404)
        space = db.one('SELECT * FROM spaces WHERE id=?', (row['space_id'],))
        require(owns(actor, space), '只能编辑自己的资源', 403)
        require(body.kind == row['kind'], '不能改变资源类型')
        if row['kind'] != 'file':
            validate_resource(body)
        else:
            require(not body.url, '文件说明不能改变文件下载地址')
        with db.transaction() as conn:
            current = conn.execute("SELECT * FROM resources WHERE id=? AND status!='deleted'",(rid,)).fetchone()
            require(current, '资源已删除，请刷新页面', 404)
            latest=dict(conn.execute('SELECT * FROM spaces WHERE id=?',(space['id'],)).fetchone())
            require(owns(actor,latest),'车位归属已改变',403)
            upload_allowed(conn, latest)
            new_status=current['status'] if body.kind=='file' and actor['admin'] else 'approved' if actor['admin'] else 'pending'
            conn.execute('UPDATE resources SET title=?,body=?,url=?,status=?,category=? WHERE id=?',
                         (body.title, body.body, body.url, new_status,
                          category_of(space['code'],body),rid))
            if actor['admin']:
                audit(conn, req, actor, '编辑资源', rid)
        return {'ok': True}

    @app.delete('/api/resources/{rid}')
    def delete_resource(rid: str, req: Request):
        actor = user(req)
        with db.transaction() as conn:
            row = conn.execute("SELECT * FROM resources WHERE id=? AND status!='deleted'", (rid,)).fetchone()
            require(row, '资源不存在', 404)
            space = conn.execute('SELECT * FROM spaces WHERE id=?', (row['space_id'],)).fetchone()
            require(owns(actor, space), '只能删除自己的资源', 403)
            if row['blob']:
                store._resolve_safe_path(row['blob']).unlink(missing_ok=True)
            conn.execute("UPDATE resources SET status='deleted',size=0 WHERE id=?", (rid,))
            clear_image_refs(conn,rid)
            if actor['admin']:
                audit(conn, req, actor, '删除资源', rid)
        return {'ok': True}

    @app.get('/api/resources/{rid}/download')
    @app.get('/api/resources/{rid}/preview')
    async def download(rid: str, req: Request):
        limit(req, 'download', 60, 60)
        actor = user(req, False)
        row = db.one("SELECT * FROM resources WHERE id=? AND status!='deleted'", (rid,))
        require(row and row['kind'] == 'file', '文件不存在', 404)
        space = db.one('SELECT * FROM spaces WHERE id=?', (row['space_id'],))
        read_access(req, space, actor)
        require(owns(actor, space) or row['status'] == 'approved', '文件尚未通过审核', 403)
        if actor and actor['admin']:
            with db.transaction() as conn:
                audit(conn, req, actor, '下载原始资源审核', rid, row['filename'])
        stem, suffix = os.path.splitext(row['filename'])
        path = Path(row['blob'])
        result = await store.get_file_response(StoredFile(str(path.parent), path.name, str(space['code']), stem, suffix))
        if req.url.path.endswith('/preview'):
            require(suffix.lower() in ('.png','.jpg','.jpeg','.gif','.webp'), '只支持安全图片预览', 403)
            return FileResponse(result.path, media_type=mimetypes.guess_type(row['filename'])[0])
        return FileResponse(result.path, media_type='application/octet-stream', headers=result.headers)

    @app.get('/api/spaces/{code}/export')
    def export(code: int, req: Request):
        actor, space = owned(req, code)
        limit(req, 'export', 5, 3600, actor['id'])
        rows = db.all("SELECT * FROM resources WHERE space_id=? AND status!='deleted' ORDER BY sort_order,created DESC,id", (space['id'],))
        bundle = io.BytesIO()
        with zipfile.ZipFile(bundle, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('车位资料.json', json.dumps({'space': public_space(space), 'resources': [public_resource(r) for r in rows]}, ensure_ascii=False, indent=2))
            for row in rows:
                if row['kind'] == 'file':
                    path = store._resolve_safe_path(row['blob'])
                    if path.exists():
                        archive.write(path, f"文件/{row['id'][:8]}-{row['filename']}")
        if actor['admin']:
            with db.transaction() as conn:
                audit(conn, req, actor, '导出车位原始资料', code)
        return Response(bundle.getvalue(), media_type='application/zip', headers=build_attachment_headers(f'小茶灵-{code}-资料.zip'))

    @app.post('/api/spaces/{code}/renewal')
    def reward_request(code: int, req: Request):
        actor, space = owned(req, code)
        require(mode == 'local-test' and ip(req) in ('127.0.0.1','::1','testclient'), '正式广告尚未接入；模拟续期仅限本机测试', 403)
        require(space['owner_id'] == actor['id'], '奖励必须与车位主绑定', 403)
        require(space['kind'] == 'monthly', '只有月租车位需要续期')
        with db.transaction() as conn:
            space = space_of(code, conn)
            require(space['expires'] - now() <= 7*DAY, '到期前 7 天才能进行下一次续期', 409)
            existing = conn.execute("SELECT * FROM rewards WHERE space_id=? AND cycle=? AND state IN ('pending','success')",
                                    (space['id'], space['expires'])).fetchone()
            if existing:
                return dict(existing)
            rid = uid()
            conn.execute("INSERT INTO rewards(id,space_id,user_id,cycle,state,created) VALUES (?,?,?,?,'pending',?)",
                         (rid, space['id'], actor['id'], space['expires'], now()))
            return dict(conn.execute('SELECT * FROM rewards WHERE id=?', (rid,)).fetchone())

    @app.post('/api/rewards/{rid}/simulate')
    def simulate(rid: str, req: Request, body: OutcomeInput):
        actor = user(req)
        require(mode == 'local-test' and ip(req) in ('127.0.0.1','::1','testclient'), '生产环境禁止模拟广告完成事件', 403)
        require(body.outcome in ('success','waiting','nofill','failed'), '未知测试结果')
        with db.transaction() as conn:
            row = conn.execute('SELECT * FROM rewards WHERE id=?', (rid,)).fetchone()
            require(row and row['user_id'] == actor['id'], '奖励事件不存在', 404)
            if row['state'] == 'success':
                return {'state': 'success', 'idempotent': True}
            require(row['state'] == 'pending', '该事件已失败，请重新申请', 409)
            space = dict(conn.execute('SELECT * FROM spaces WHERE id=?', (row['space_id'],)).fetchone())
            if body.outcome == 'success':
                require(space['expires'] == row['cycle'] and space['owner_id'] == actor['id'], '车位周期或归属已改变，请重新申请', 409)
                end = max(space['expires'], now()) + 30*DAY
                conn.execute('UPDATE spaces SET expires=? WHERE id=?', (end, space['id']))
                conn.execute("UPDATE rewards SET state='success',applied=?,reason='本机测试模拟' WHERE id=?", (now(), rid))
                return {'state': 'success', 'expires': end, 'idempotent': False}
            if body.outcome != 'waiting':
                conn.execute("UPDATE rewards SET state='failed',reason=? WHERE id=?", (body.outcome, rid))
            return {'state': 'pending' if body.outcome == 'waiting' else 'failed', 'message': '等待验证，请勿重复提交' if body.outcome == 'waiting' else '未消耗续期机会，可重新申请'}

    @app.get('/api/my/rewards')
    def my_rewards(req: Request):
        actor = user(req)
        return db.all('SELECT r.*,s.code FROM rewards r JOIN spaces s ON s.id=r.space_id WHERE user_id=? ORDER BY created DESC LIMIT 200', (actor['id'],))

    @app.post('/api/spaces/{code}/reports')
    def report(code: int, req: Request, body: ReportInput):
        limit(req, 'report', 5, 3600)
        challenge(req, body.challenge_id, body.answer)
        space = space_of(code)
        if body.resource_id:
            require(db.one('SELECT id FROM resources WHERE id=? AND space_id=?', (body.resource_id, space['id'])), '资源不属于这个车位')
        with db.transaction() as conn:
            conn.execute('INSERT INTO reports(id,space_id,resource_id,reason,created) VALUES (?,?,?,?,?)',
                         (uid(), space['id'], body.resource_id, body.reason, now()))
        return {'ok': True}

    @app.post('/api/market')
    def publish_market(req: Request, body: MarketInput):
        actor = user(req)
        limit(req, 'market', 5, DAY, actor['id'])
        require(body.kind in ('sale','wanted','transfer'), '请选择出售、求购或转让')
        require(body.body.strip(), '请输入市场信息内容')
        require(body.code not in OFFICIAL, '官方号码不能发布出售、求购或转让信息')
        if body.kind in ('sale','transfer'):
            require(body.code, '请选择自己的永久车位')
            space = space_of(body.code)
            require(space['owner_id'] == actor['id'] and space['kind'] == 'permanent' and space['enabled'], '仅能发布自己已开通的永久车位', 403)
            require(verify_password(body.password, actor['password_hash']), '请验证登录密码', 403)
        with db.transaction() as conn:
            conn.execute('INSERT INTO market(id,user_id,code,kind,body,created) VALUES (?,?,?,?,?,?)',
                         (uid(), actor['id'], body.code, body.kind, body.body, now()))
        return {'ok': True, 'message': '信息已提交审核'}

    @app.get('/api/admin/dashboard')
    def dashboard(req: Request):
        admin(req)
        spaces = db.all('SELECT * FROM spaces')
        config = db.config()
        total = db.one("SELECT COALESCE(SUM(size),0) AS n FROM resources WHERE status!='deleted'")['n']
        return {'users': db.one('SELECT COUNT(*) AS n FROM users')['n'],
                'permanent': sum(s['kind']=='permanent' and s['enabled'] for s in spaces),
                'monthly': sum(s['kind']=='monthly' for s in spaces),
                'used_codes': len(spaces), 'remaining_codes': 90000-len(spaces),
                'frozen': sum(status(s)=='frozen' for s in spaces),
                'daily_uploads': db.one("SELECT COUNT(*) AS n FROM resources WHERE kind='file' AND created>=?",
                                       (int(datetime.now(timezone(timedelta(hours=8))).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()),))['n'],
                'storage_bytes': total, 'remaining_bytes': max(0, config['budget']-total),
                'pending_resources': db.one("SELECT COUNT(*) AS n FROM resources WHERE status='pending'")['n'],
                'storage_warning': total > 0 and total >= max(1, config['budget']*config['warning_percent']//100 - MAX_FILE),
                'code_warning': len(spaces) >= 81000, 'config': config}

    @app.post('/api/official/{code}/submissions')
    def submit_official(code: int, req: Request, body: SubmissionInput):
        actor=user(req)
        require(code in (66666,10000), '此官方主页不接受普通投稿')
        limit(req,'official-submission',5,DAY,actor['id'])
        validate_resource(body)
        category=category_of(code,body)
        require(not db.config()['uploads_paused'], '管理员已暂停新增投稿', 503)
        space=space_of(code)
        rid=uid()
        with db.transaction() as conn:
            conn.execute('INSERT INTO official_submissions(id,user_id,space_id,kind,title,body,url,category,created) VALUES (?,?,?,?,?,?,?,?,?)',
                         (rid,actor['id'],space['id'],body.kind,body.title,body.body,body.url,category,now()))
        return {'id':rid,'state':'pending','message':'已提交管理员审核，审核通过后才公开'}

    @app.get('/api/my/submissions')
    def my_submissions(req: Request):
        actor=user(req)
        return db.all('SELECT t.*,s.code FROM official_submissions t JOIN spaces s ON s.id=t.space_id WHERE user_id=? ORDER BY created DESC LIMIT 200',(actor['id'],))

    @app.get('/api/my/market')
    def my_market(req: Request):
        actor=user(req)
        return db.all('SELECT * FROM market WHERE user_id=? ORDER BY created DESC LIMIT 200',(actor['id'],))

    @app.get('/api/admin/records/{table}')
    def records(table: str, req: Request, page: int = 1):
        actor = admin(req)
        require(table in ('users','spaces','resources','reports','rewards','audit','security_events','market','official_submissions'), '未知管理列表')
        require(1 <= page <= 10000, '页码不正确')
        if table == 'resources':
            rows = db.all('SELECT r.*,s.code,s.kind AS space_kind,u.username AS original_owner FROM resources r JOIN spaces s ON s.id=r.space_id LEFT JOIN users u ON u.id=r.created_owner_id ORDER BY r.created DESC LIMIT 100 OFFSET ?', ((page-1)*100,))
            with db.transaction() as conn:
                audit(conn, req, actor, '查看原始资源列表', page)
            rows = [public_resource(r) for r in rows]
        elif table == 'spaces':
            rows = [public_space(r) for r in db.all('SELECT s.*,u.username FROM spaces s LEFT JOIN users u ON u.id=s.owner_id ORDER BY s.created DESC LIMIT 100 OFFSET ?', ((page-1)*100,))]
        elif table == 'users':
            rows = db.all('SELECT id,username,admin,disabled,created FROM users ORDER BY created DESC LIMIT 100 OFFSET ?', ((page-1)*100,))
        elif table == 'official_submissions':
            rows=db.all('SELECT t.*,s.code,u.username FROM official_submissions t JOIN spaces s ON s.id=t.space_id JOIN users u ON u.id=t.user_id ORDER BY t.created DESC LIMIT 100 OFFSET ?',((page-1)*100,))
            with db.transaction() as conn:
                audit(conn,req,actor,'查看官方投稿原文',page)
        else:
            rows = db.all(f'SELECT * FROM {table} ORDER BY created DESC LIMIT 100 OFFSET ?', ((page-1)*100,))
        return {'items': rows, 'page': page, 'total': db.one(f'SELECT COUNT(*) AS n FROM {table}')['n']}

    @app.post('/api/admin/resources/{rid}')
    def review_resource(rid: str, req: Request, body: AdminResourceInput):
        actor = admin(req)
        require(body.action in ('approve','reject','delete'), '未知审核操作')
        with db.transaction() as conn:
            row = conn.execute("SELECT * FROM resources WHERE id=? AND status!='deleted'", (rid,)).fetchone()
            require(row, '资源不存在', 404)
            target = {'approve':'approved', 'reject':'rejected','delete':'deleted'}[body.action]
            if target == 'deleted' and row['blob']:
                store._resolve_safe_path(row['blob']).unlink(missing_ok=True)
            conn.execute('UPDATE resources SET status=?,review_note=?,size=? WHERE id=?',
                         (target, body.reason, 0 if target=='deleted' else row['size'], rid))
            conn.execute('UPDATE official_submissions SET state=?,review_note=? WHERE resource_id=?',
                         ('approved' if target=='approved' else 'rejected',body.reason,rid))
            if target=='deleted':
                clear_image_refs(conn,rid)
            audit(conn, req, actor, '资源审核:'+body.action, rid, body.reason)
        return {'ok': True}

    @app.post('/api/admin/spaces/{code}')
    def manage_space(code: int, req: Request, body: AdminSpaceInput):
        actor = admin(req)
        actions = ('freeze','restore','renew','shorten','quota','activate','owner','revoke')
        require(body.action in actions, '未知管理操作')
        with db.transaction() as conn:
            space = space_of(code, conn)
            require(space['kind'] != 'official' or body.action == 'quota', '官方号码永久预留，只能编辑内容或调整容量', 403)
            if body.action == 'freeze':
                conn.execute('UPDATE spaces SET frozen=1 WHERE id=?', (space['id'],))
            elif body.action == 'restore':
                conn.execute('UPDATE spaces SET frozen=0 WHERE id=?', (space['id'],))
            elif body.action in ('renew','shorten'):
                require(space['kind'] == 'monthly', '只有月租车位可以调整有效期')
                end = max(now(), space['expires'])+body.days*DAY if body.action=='renew' else space['expires']-body.days*DAY
                conn.execute('UPDATE spaces SET expires=? WHERE id=?', (end, space['id']))
                conn.execute("UPDATE rewards SET state='failed',reason='管理员调整周期' WHERE space_id=? AND state='pending'", (space['id'],))
            elif body.action == 'quota':
                require(body.quota_mb*MB >= used(conn, space['id']), '新容量不能小于已占用空间')
                conn.execute('UPDATE spaces SET quota=? WHERE id=?', (body.quota_mb*MB, space['id']))
            elif body.action == 'activate':
                require(space['kind']=='permanent', '仅支持永久车位手动开通')
                conn.execute('UPDATE spaces SET enabled=1,frozen=0 WHERE id=?', (space['id'],))
            elif body.action == 'revoke':
                require(space['kind']=='permanent', '仅支持撤销永久车位使用权限')
                # 不回收号码或销毁资料；仍为原用户保留归属，管理员可重新开通。
                conn.execute('UPDATE spaces SET enabled=0 WHERE id=?', (space['id'],))
            else:
                require(space['kind']=='permanent', '仅支持永久车位变更归属')
                require(verify_password(body.password, actor['password_hash']), '请再次验证管理员登录密码', 403)
                require(conn.execute("SELECT id FROM market WHERE code=? AND user_id=? AND kind='transfer' AND state='approved'",
                                     (code, space['owner_id'])).fetchone(), '需要原车位主验证登录密码并提交转让申请，管理员审核后才能变更归属', 403)
                target = conn.execute('SELECT * FROM users WHERE username=? AND disabled=0', (body.username,)).fetchone()
                require(target, '接收账号不存在或已被停用')
                # 只转号码使用权。原用户文件保持原归属，必须先自行导出和清空。
                require(not conn.execute("SELECT id FROM resources WHERE space_id=? AND status!='deleted'", (space['id'],)).fetchone(), '转让前须由原车位主导出并清空资源，避免转交私人资料')
                conn.execute("UPDATE spaces SET owner_id=?,password_hash='',description='',avatar_resource_id=NULL,background_resource_id=NULL,page_theme='white',background_style='plain',title=?,enabled=1,frozen=0 WHERE id=?",
                             (target['id'], target['username']+'的永久车位', space['id']))
                conn.execute("UPDATE market SET state='rejected',review_note='已完成权属变更，原交易信息撤下' WHERE user_id=? AND code=? AND kind IN ('sale','transfer') AND state IN ('pending','approved')",
                             (space['owner_id'],code))
                conn.execute('DELETE FROM grants WHERE space_id=?', (space['id'],))
            audit(conn, req, actor, '车位管理:'+body.action, code, body.reason+('；接收账号:'+body.username if body.action=='owner' else ''))
        return {'ok': True}

    @app.post('/api/admin/users/{user_id}')
    def manage_user(user_id: str, req: Request, body: UserStateInput):
        actor = admin(req)
        with db.transaction() as conn:
            target = conn.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
            require(target, '用户不存在', 404)
            require(not target['admin'], 'V1 不允许通过后台停用管理员', 403)
            conn.execute('UPDATE users SET disabled=? WHERE id=?', (int(body.disabled), user_id))
            if body.disabled:
                conn.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
            audit(conn, req, actor, '停用账号' if body.disabled else '恢复账号', user_id, body.reason)
        return {'ok': True}

    @app.post('/api/admin/config')
    def update_config(req: Request, body: ConfigInput):
        actor = admin(req)
        with db.transaction() as conn:
            values = {'budget': body.budget_mb*MB, 'uploads_paused': body.uploads_paused, 'warning_percent': body.warning_percent}
            for key, value in values.items():
                conn.execute('UPDATE config SET value=? WHERE key=?', (json.dumps(value), key))
            audit(conn, req, actor, '修改存储与上传设置', '全站', json.dumps(values))
        return {'ok': True}

    @app.post('/api/admin/review/{table}/{rid}')
    def review_record(table: str, rid: str, req: Request, body: ReviewInput):
        actor = admin(req)
        require(table in ('reports','market'), '未知审核列表')
        require(body.state in (('resolved',) if table=='reports' else ('approved','rejected')), '审核状态不正确')
        with db.transaction() as conn:
            row=conn.execute(f'SELECT * FROM {table} WHERE id=?', (rid,)).fetchone()
            require(row, '记录不存在', 404)
            if table=='market' and body.state=='approved' and row['kind'] in ('sale','transfer'):
                current=conn.execute('SELECT owner_id,kind FROM spaces WHERE code=?',(row['code'],)).fetchone()
                require(current and current['kind']=='permanent' and current['owner_id']==row['user_id'],
                        '该交易信息的原车位主已不再持有号码，不能重新发布',409)
            conn.execute(f'UPDATE {table} SET state=? WHERE id=?', (body.state, rid))
            if table=='market':
                conn.execute('UPDATE market SET review_note=? WHERE id=?',(body.reason,rid))
            audit(conn, req, actor, '处理:'+table, rid, body.reason)
        return {'ok': True}

    @app.post('/api/admin/submissions/{rid}')
    def review_submission(rid: str, req: Request, body: ReviewInput):
        actor=admin(req)
        require(body.state in ('approved','rejected'), '审核结果不正确')
        with db.transaction() as conn:
            row=conn.execute('SELECT * FROM official_submissions WHERE id=?',(rid,)).fetchone()
            require(row,'投稿不存在',404)
            source=conn.execute('SELECT disabled FROM users WHERE id=?',(row['user_id'],)).fetchone()
            require(body.state!='approved' or (source and not source['disabled']), '投稿账号已被停用',403)
            resource_id=row['resource_id']
            if body.state=='approved':
                if not resource_id:
                    resource_id=uid()
                    conn.execute('INSERT INTO resources(id,space_id,kind,title,body,url,status,created,sort_order,category) VALUES (?,?,?,?,?,?,?,?,?,?)',
                                 (resource_id,row['space_id'],row['kind'],row['title'],row['body'],row['url'],'approved',now(),next_order(conn,row['space_id']),row['category']))
                else:
                    existing=conn.execute('SELECT status FROM resources WHERE id=?',(resource_id,)).fetchone()
                    require(existing and existing['status']!='deleted','已删除的投稿资源不能重新发布',409)
                    conn.execute("UPDATE resources SET status='approved',review_note=? WHERE id=?",(body.reason,resource_id))
            elif resource_id:
                conn.execute("UPDATE resources SET status='rejected',review_note=? WHERE id=? AND status!='deleted'",(body.reason,resource_id))
            conn.execute('UPDATE official_submissions SET state=?,review_note=?,resource_id=? WHERE id=?',(body.state,body.reason,resource_id,rid))
            audit(conn,req,actor,'官方投稿审核:'+body.state,rid,body.reason)
        return {'ok':True,'resource_id':resource_id}

    app.mount('/static', StaticFiles(directory=BASE / 'static'), name='static')

    @app.get('/')
    @app.get('/s/{code}')
    @app.get('/p/{code}')
    @app.get('/account')
    @app.get('/admin')
    def index():
        return FileResponse(BASE / 'static' / 'index.html')

    return app


if __name__ == '__main__':
    import uvicorn
    mode = os.getenv('XCT_MODE', 'local-test')
    port = int(os.getenv('XCT_PORT', '8765'))
    print(f'小茶灵工具集已启动：http://127.0.0.1:{port}；按 Ctrl+C 安全关闭。环境：{mode}', flush=True)
    # 始终仅监听本机；公网部署需要独立评估 HTTPS、代理与正式广告验证。
    app = create_app(mode=mode)
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning', access_log=False, proxy_headers=False))
    app.state.server = server
    server.run()
