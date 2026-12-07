"""独立 SQLite 数据库；号码、奖励与容量检查在写事务中完成。"""
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from contextlib import closing

OFFICIAL = {11111: ('车位最新公告', '欢迎来到小茶灵工具集。一个暗号，找到你需要的工具。'),
            66666: ('广告与品牌合作', '品牌合作信息由管理员审核发布。'),
            88888: ('车位交易市场', '出售、求购、转让信息需审核。请核验账号归属；V1 不收款、不担保交易。'),
            10000: ('公共工具箱', '免费工具、教程与项目链接，由管理员维护。')}
DAY = 86400
MB = 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE UNIQUE,
 password_hash TEXT NOT NULL, admin INTEGER NOT NULL DEFAULT 0, disabled INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), csrf TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS challenges(id TEXT PRIMARY KEY, answer_hash TEXT NOT NULL, ip TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS spaces(id TEXT PRIMARY KEY, code INTEGER NOT NULL UNIQUE CHECK(code BETWEEN 10000 AND 99999),
 owner_id TEXT REFERENCES users(id), kind TEXT NOT NULL CHECK(kind IN ('official','monthly','permanent')),
 title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', password_hash TEXT NOT NULL DEFAULT '',
 expires INTEGER, frozen INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1, quota INTEGER NOT NULL DEFAULT 52428800, created INTEGER NOT NULL,
 CHECK((kind='official' AND code IN (11111,66666,88888,10000) AND owner_id IS NULL) OR
 (kind!='official' AND code NOT IN (11111,66666,88888,10000) AND owner_id IS NOT NULL)));
CREATE UNIQUE INDEX IF NOT EXISTS one_free_space ON spaces(owner_id) WHERE kind='monthly';
CREATE TABLE IF NOT EXISTS resources(id TEXT PRIMARY KEY, space_id TEXT NOT NULL REFERENCES spaces(id),
 kind TEXT NOT NULL CHECK(kind IN ('file','text','link')), title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
 filename TEXT NOT NULL DEFAULT '', mime TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0, blob TEXT NOT NULL DEFAULT '',
 sha256 TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','deleted')),
 review_note TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS resource_space ON resources(space_id,status);
CREATE TABLE IF NOT EXISTS grants(token_hash TEXT PRIMARY KEY, space_id TEXT NOT NULL REFERENCES spaces(id), ip TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rewards(id TEXT PRIMARY KEY, space_id TEXT NOT NULL REFERENCES spaces(id), user_id TEXT NOT NULL REFERENCES users(id),
 cycle INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('pending','success','failed')), reason TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL, applied INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS one_cycle_reward ON rewards(space_id,cycle) WHERE state IN ('pending','success');
CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY, space_id TEXT NOT NULL REFERENCES spaces(id), resource_id TEXT REFERENCES resources(id),
 reason TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS market(id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), code INTEGER, kind TEXT NOT NULL,
 body TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL,
 detail TEXT NOT NULL, ip TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS security_events(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, actor TEXT NOT NULL, ip TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS limits(key TEXT PRIMARY KEY, start INTEGER NOT NULL, count INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY,value TEXT NOT NULL);
"""
SCHEMA_VERSION = 3


def migrate_v2(db):
    """仅追加字段；重复启动不重置版本、不改变号码或删除资料。"""
    additions = {
        'spaces': {
            'avatar_resource_id': 'TEXT REFERENCES resources(id)',
            'background_resource_id': 'TEXT REFERENCES resources(id)',
            'page_theme': "TEXT NOT NULL DEFAULT 'white' CHECK(page_theme IN ('white','wood'))",
            'background_style': "TEXT NOT NULL DEFAULT 'plain' CHECK(background_style IN ('plain','mist','tea','sand'))",
        },
        'resources': {
            'sort_order': 'INTEGER NOT NULL DEFAULT 0',
            'category': "TEXT NOT NULL DEFAULT ''",
        },
    }
    for table, columns in additions.items():
        existing = {r[1] for r in db.execute('PRAGMA table_info('+table+')')}
        for column, definition in columns.items():
            if column not in existing:
                db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
    db.execute("""CREATE TABLE IF NOT EXISTS official_submissions(
      id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), space_id TEXT NOT NULL REFERENCES spaces(id),
      kind TEXT NOT NULL CHECK(kind IN ('text','link')), title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
      url TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'pending'
      CHECK(state IN ('pending','approved','rejected')), resource_id TEXT REFERENCES resources(id),
      review_note TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL)""")
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS submission_resource ON official_submissions(resource_id) WHERE resource_id IS NOT NULL')
    db.execute('CREATE INDEX IF NOT EXISTS resource_order ON resources(space_id,sort_order,created)')
    db.execute("""UPDATE resources SET category=CASE WHEN kind='text' THEN '教程' ELSE '工具' END
      WHERE category='' AND space_id IN (SELECT id FROM spaces WHERE code=10000)""")
    db.execute("UPDATE resources SET category='合作' WHERE category='' AND space_id IN (SELECT id FROM spaces WHERE code=66666)")
    db.execute('PRAGMA user_version=2')


def migrate_v3(db):
    """原车位主的历史记录不能随号码转让给新主人。"""
    columns={r[1] for r in db.execute('PRAGMA table_info(resources)')}
    if 'created_owner_id' not in columns:
        db.execute('ALTER TABLE resources ADD COLUMN created_owner_id TEXT REFERENCES users(id)')
        # 若旧版发生过转让且已删除记录早于转让，无法可靠追溯原主，保留给管理员核实。
        db.execute("""UPDATE resources SET created_owner_id=(SELECT owner_id FROM spaces WHERE id=resources.space_id)
          WHERE NOT (status='deleted' AND EXISTS (
            SELECT 1 FROM audit a JOIN spaces s ON s.id=resources.space_id
            WHERE a.action='车位管理:owner' AND a.target=CAST(s.code AS TEXT) AND a.created>=resources.created))""")
    market_columns={r[1] for r in db.execute('PRAGMA table_info(market)')}
    if 'review_note' not in market_columns:
        db.execute("ALTER TABLE market ADD COLUMN review_note TEXT NOT NULL DEFAULT ''")
    db.execute('CREATE INDEX IF NOT EXISTS resource_creation_owner ON resources(created_owner_id,created)')
    db.execute('PRAGMA user_version=3')

def uid():
    return uuid.uuid4().hex

class Database:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version > SCHEMA_VERSION:
                raise ValueError('数据库来自较新版本，不能用旧程序覆盖。请使用对应版本。')
            db.executescript(SCHEMA)
            with db:
                db.execute('BEGIN IMMEDIATE')
                if version < 2:
                    migrate_v2(db)
                if version < 3:
                    migrate_v3(db)
                for key, value in {'budget': 1024 * MB, 'uploads_paused': False, 'warning_percent': 90}.items():
                    db.execute('INSERT OR IGNORE INTO config VALUES (?,?)', (key, json.dumps(value)))
                for code, (title, description) in OFFICIAL.items():
                    db.execute("INSERT OR IGNORE INTO spaces(id,code,kind,title,description,created) VALUES (?,?,'official',?,?,?)",
                               (uid(), code, title, description, int(time.time())))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA journal_mode=WAL')
        return db

    @contextmanager
    def transaction(self):
        db = self.connect()
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def one(self, sql, args=()):
        with closing(self.connect()) as db:
            row = db.execute(sql, args).fetchone()
            return dict(row) if row else None

    def all(self, sql, args=()):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute(sql, args).fetchall()]

    def config(self):
        return {r['key']: json.loads(r['value']) for r in self.all('SELECT * FROM config')}

def status(space, now=None):
    now = int(time.time()) if now is None else now
    if not space['enabled']:
        return 'pending'
    if space['frozen']:
        return 'frozen'
    if space['kind'] != 'monthly' or space['expires'] > now:
        return 'active'
    return 'grace' if now < space['expires'] + 30 * DAY else 'frozen'
