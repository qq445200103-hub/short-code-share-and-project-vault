-- 原始 V1 数据库结构快照；仅保留公开官方说明与默认设置。
BEGIN TRANSACTION;
CREATE TABLE audit(id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL,
 detail TEXT NOT NULL, ip TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE challenges(id TEXT PRIMARY KEY, answer_hash TEXT NOT NULL, ip TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE config(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE grants(token_hash TEXT PRIMARY KEY, space_id TEXT NOT NULL REFERENCES spaces(id), ip TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE limits(key TEXT PRIMARY KEY, start INTEGER NOT NULL, count INTEGER NOT NULL);
CREATE TABLE market(id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), code INTEGER, kind TEXT NOT NULL,
 body TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', created INTEGER NOT NULL);
CREATE TABLE reports(id TEXT PRIMARY KEY, space_id TEXT NOT NULL REFERENCES spaces(id), resource_id TEXT REFERENCES resources(id),
 reason TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', created INTEGER NOT NULL);
CREATE TABLE resources(id TEXT PRIMARY KEY, space_id TEXT NOT NULL REFERENCES spaces(id),
 kind TEXT NOT NULL CHECK(kind IN ('file','text','link')), title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
 filename TEXT NOT NULL DEFAULT '', mime TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0, blob TEXT NOT NULL DEFAULT '',
 sha256 TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','deleted')),
 review_note TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL);
CREATE TABLE rewards(id TEXT PRIMARY KEY, space_id TEXT NOT NULL REFERENCES spaces(id), user_id TEXT NOT NULL REFERENCES users(id),
 cycle INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('pending','success','failed')), reason TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL, applied INTEGER);
CREATE TABLE security_events(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, actor TEXT NOT NULL, ip TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE sessions(token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), csrf TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE spaces(id TEXT PRIMARY KEY, code INTEGER NOT NULL UNIQUE CHECK(code BETWEEN 10000 AND 99999),
 owner_id TEXT REFERENCES users(id), kind TEXT NOT NULL CHECK(kind IN ('official','monthly','permanent')),
 title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', password_hash TEXT NOT NULL DEFAULT '',
 expires INTEGER, frozen INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1, quota INTEGER NOT NULL DEFAULT 52428800, created INTEGER NOT NULL,
 CHECK((kind='official' AND code IN (11111,66666,88888,10000) AND owner_id IS NULL) OR
 (kind!='official' AND code NOT IN (11111,66666,88888,10000) AND owner_id IS NOT NULL)));
CREATE TABLE users(id TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE UNIQUE,
 password_hash TEXT NOT NULL, admin INTEGER NOT NULL DEFAULT 0, disabled INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL);
INSERT INTO spaces(id,code,owner_id,kind,title,description,password_hash,expires,frozen,enabled,quota,created) VALUES('6fab660ba2d44ed3b5eaf099abda398f',11111,NULL,'official','车位最新公告','欢迎来到小茶灵工具集。一个暗号，找到你需要的工具。','',NULL,0,1,52428800,1791863123);
INSERT INTO spaces(id,code,owner_id,kind,title,description,password_hash,expires,frozen,enabled,quota,created) VALUES('544b43f4b0ff4588a275ab3bb7b816af',66666,NULL,'official','广告与品牌合作','品牌合作信息由管理员审核发布。','',NULL,0,1,52428800,1791863123);
INSERT INTO spaces(id,code,owner_id,kind,title,description,password_hash,expires,frozen,enabled,quota,created) VALUES('556802db26594772a28e364be28837ec',88888,NULL,'official','车位交易市场','出售、求购、转让信息需审核。请核验账号归属；V1 不收款、不担保交易。','',NULL,0,1,52428800,1791863123);
INSERT INTO spaces(id,code,owner_id,kind,title,description,password_hash,expires,frozen,enabled,quota,created) VALUES('fe08f0e0ce674bbf88abcb702388a15a',10000,NULL,'official','公共工具箱','免费工具、教程与项目链接，由管理员维护。','',NULL,0,1,52428800,1791863123);
INSERT INTO config(key,value) VALUES('budget','1073741824');
INSERT INTO config(key,value) VALUES('uploads_paused','false');
INSERT INTO config(key,value) VALUES('warning_percent','90');
CREATE UNIQUE INDEX one_cycle_reward ON rewards(space_id,cycle) WHERE state IN ('pending','success');
CREATE UNIQUE INDEX one_free_space ON spaces(owner_id) WHERE kind='monthly';
CREATE INDEX resource_space ON resources(space_id,status);
PRAGMA user_version=1;
COMMIT;
