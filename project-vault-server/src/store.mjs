import { DatabaseSync } from 'node:sqlite';
import { createHash, randomUUID } from 'node:crypto';
import { mkdirSync } from 'node:fs';
import { dirname } from 'node:path';

export const VERSION = '0.1.0';
export const hash = value => createHash('sha256').update(value).digest('hex');
const kinds = ['state', 'decision', 'result', 'handbook', 'next'];
const types = { '.md': 'text/markdown', '.txt': 'text/plain', '.json': 'application/json' };
export class InputError extends Error {
  constructor(message, status = 400) { super(message); this.status = status; }
}
function text(value, name, max = 20000) {
  if (typeof value !== 'string' || !value.trim() || value.length > max || value.includes('\0')) {
    throw new InputError(`${name}不能为空，且不能超过${max}个字符`);
  }
  return value;
}
function id(value, name) {
  if (typeof value !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,79}$/.test(value)) throw new InputError(`${name}格式错误`);
  return value;
}
function noExtra(value, keys, label) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).some(k => !keys.includes(k))) {
    throw new InputError(`${label}包含未知字段或格式错误`);
  }
}
export function validateBundle(input) {
  noExtra(input, ['schemaVersion', 'batchId', 'project', 'records', 'artifacts'], '资料包');
  if (input.schemaVersion !== 1) throw new InputError('不支持的资料包版本');
  id(input.batchId, '批次编号');
  noExtra(input.project, ['id', 'name', 'summary', 'status'], '项目');
  id(input.project.id, '项目编号'); text(input.project.name, '项目名称', 160);
  text(input.project.summary, '项目说明', 3000); text(input.project.status, '项目状态', 80);
  if (!Array.isArray(input.records) || input.records.length < 1 || input.records.length > 64) throw new InputError('每包需有1至64条记录');
  if (!Array.isArray(input.artifacts) || input.artifacts.length > 16) throw new InputError('附件最多16个');
  const keys = new Set();
  for (const r of input.records) {
    noExtra(r, ['key', 'title', 'kind', 'content', 'source'], '记录');
    id(r.key, '记录编号'); if (keys.has(r.key)) throw new InputError('资料包内记录编号重复'); keys.add(r.key);
    text(r.title, '记录标题', 180); text(r.content, '记录正文');
    if (!kinds.includes(r.kind)) throw new InputError('记录类别错误');
    noExtra(r.source, ['label', 'sha256'], '来源'); text(r.source.label, '来源说明', 400);
    if (!/^[a-f0-9]{64}$/.test(r.source.sha256)) throw new InputError('来源SHA256格式错误');
  }
  const names = new Set();
  for (const a of input.artifacts) {
    noExtra(a, ['name', 'mediaType', 'base64', 'sha256'], '附件');
    text(a.name, '附件名称', 120);
    if (/[\\/:\x00-\x1f]/.test(a.name) || a.name.startsWith('.') || a.name.includes('..')) throw new InputError('附件名只能是文件名，不能包含路径');
    const ext = a.name.slice(a.name.lastIndexOf('.')).toLowerCase();
    if (!types[ext] || types[ext] !== a.mediaType) throw new InputError('试点仅接收Markdown、TXT和JSON');
    if (names.has(a.name)) throw new InputError('附件名称重复'); names.add(a.name);
    if (typeof a.base64 !== 'string' || a.base64.length > 180000 || !/^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(a.base64)) throw new InputError('附件编码错误或文件过大');
    const bytes = Buffer.from(a.base64, 'base64');
    if (bytes.length < 1 || bytes.length > 128000 || hash(bytes) !== a.sha256) throw new InputError('附件校验失败或文件过大');
    try { new TextDecoder('utf-8', { fatal: true }).decode(bytes); } catch { throw new InputError('附件必须是UTF-8文本'); }
  }
  return structuredClone(input);
}

export class Store {
  constructor(path) {
    mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
    this.db = new DatabaseSync(path, { timeout: 5000 });
    this.db.exec(`PRAGMA foreign_keys=ON; PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;
      CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, summary TEXT NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS records(project_id TEXT NOT NULL REFERENCES projects(id), key TEXT NOT NULL, revision INTEGER NOT NULL,
        title TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, source_label TEXT NOT NULL, source_sha TEXT NOT NULL, digest TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY(project_id,key,revision));
      CREATE TABLE IF NOT EXISTS artifacts(id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, media_type TEXT NOT NULL,
        sha256 TEXT NOT NULL, bytes BLOB NOT NULL, created_at TEXT NOT NULL, UNIQUE(project_id,name,sha256));
      CREATE TABLE IF NOT EXISTS imports(batch_id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), digest TEXT NOT NULL, receipt TEXT NOT NULL, created_at TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, action TEXT NOT NULL, project_id TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL);
      PRAGMA user_version=1;`);
  }
  close() { this.db.close(); }
  projects() {
    return this.db.prepare(`SELECT p.*, (SELECT COUNT(DISTINCT key) FROM records r WHERE r.project_id=p.id) AS record_count,
      (SELECT COUNT(*) FROM artifacts a WHERE a.project_id=p.id) AS artifact_count FROM projects p ORDER BY p.updated_at DESC`).all();
  }
  requireProject(projectId) {
    const project = this.db.prepare('SELECT * FROM projects WHERE id=?').get(projectId);
    if (!project) throw new InputError('没有找到这个项目', 404);
    return project;
  }
  records(projectId, query = '') {
    this.requireProject(projectId);
    if (query.length > 120) throw new InputError('搜索词不能超过120个字符');
    return this.db.prepare(`SELECT r.* FROM records r WHERE project_id=? AND revision=(SELECT MAX(t.revision) FROM records t WHERE t.project_id=r.project_id AND t.key=r.key)
      AND (?='' OR instr(lower(title || char(10) || content || char(10) || source_label),lower(?))>0) ORDER BY kind,key`).all(projectId, query, query);
  }
  artifacts(projectId) {
    this.requireProject(projectId);
    return this.db.prepare('SELECT id,name,media_type,sha256,length(bytes) AS size,created_at FROM artifacts WHERE project_id=? ORDER BY name,created_at DESC').all(projectId);
  }
  artifact(projectId, artifactId) {
    const item = this.db.prepare('SELECT * FROM artifacts WHERE project_id=? AND id=?').get(projectId, artifactId);
    if (!item) throw new InputError('没有找到附件', 404);
    return item;
  }
  history(projectId) {
    this.requireProject(projectId);
    return this.db.prepare('SELECT action,detail,created_at FROM audit WHERE project_id=? ORDER BY id DESC LIMIT 30').all(projectId);
  }
  import(input) {
    const b = validateBundle(input), digest = hash(JSON.stringify(b));
    const existing = this.db.prepare('SELECT digest,receipt FROM imports WHERE batch_id=?').get(b.batchId);
    if (existing) {
      if (existing.digest !== digest) throw new InputError('这个批次编号已用于不同内容，请使用新的批次编号', 409);
      return { ...JSON.parse(existing.receipt), replay: true };
    }
    const now = new Date().toISOString();
    const receipt = { batchId: b.batchId, projectId: b.project.id, inserted: 0, revised: 0, unchanged: 0, artifactsAdded: 0, replay: false, importedAt: now };
    this.db.exec('BEGIN IMMEDIATE');
    try {
      this.db.prepare(`INSERT INTO projects VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,summary=excluded.summary,status=excluded.status,updated_at=excluded.updated_at`)
        .run(b.project.id, b.project.name, b.project.summary, b.project.status, now);
      for (const r of b.records) {
        const previous = this.db.prepare('SELECT revision,digest FROM records WHERE project_id=? AND key=? ORDER BY revision DESC LIMIT 1').get(b.project.id, r.key);
        const contentHash = hash(JSON.stringify(r));
        if (previous?.digest === contentHash) { receipt.unchanged++; continue; }
        this.db.prepare('INSERT INTO records VALUES (?,?,?,?,?,?,?,?,?,?)').run(b.project.id, r.key, (previous?.revision ?? 0) + 1, r.title, r.kind, r.content, r.source.label, r.source.sha256, contentHash, now);
        previous ? receipt.revised++ : receipt.inserted++;
      }
      for (const a of b.artifacts) {
        const result = this.db.prepare('INSERT OR IGNORE INTO artifacts VALUES (?,?,?,?,?,?,?)').run(randomUUID(), b.project.id, a.name, a.mediaType, a.sha256, Buffer.from(a.base64, 'base64'), now);
        receipt.artifactsAdded += Number(result.changes);
      }
      this.db.prepare('INSERT INTO imports VALUES (?,?,?,?,?)').run(b.batchId, b.project.id, digest, JSON.stringify(receipt), now);
      this.db.prepare('INSERT INTO audit(action,project_id,detail,created_at) VALUES (?,?,?,?)').run('import', b.project.id, JSON.stringify(receipt), now);
      this.db.exec('COMMIT'); return receipt;
    } catch (error) { this.db.exec('ROLLBACK'); throw error; }
  }
  export(projectId) {
    const p = this.requireProject(projectId);
    return {
      schemaVersion: 1, batchId: `export-${randomUUID()}`,
      project: { id: p.id, name: p.name, summary: p.summary, status: p.status },
      records: this.records(projectId).map(r => ({ key: r.key, title: r.title, kind: r.kind, content: r.content, source: { label: r.source_label, sha256: r.source_sha } })),
      artifacts: this.artifacts(projectId).map(a => ({ name: a.name, mediaType: a.media_type, sha256: a.sha256, base64: Buffer.from(this.artifact(projectId, a.id).bytes).toString('base64') }))
    };
  }
}
