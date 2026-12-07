import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { backup } from 'node:sqlite';
import http from 'node:http';
import { Store, hash } from '../src/store.mjs';
import { makeServer } from '../src/server.mjs';

const root = fileURLToPath(new URL('../reports/', import.meta.url));
mkdirSync(root, { recursive: true });
const work = mkdtempSync(join(root, 'test-'));
function bundle(batchId = 'first') {
  const bytes = Buffer.from('已完成的成果保持原样。', 'utf8');
  return { schemaVersion: 1, batchId,
    project: { id: 'test-project', name: '测试项目', summary: '仅测试数据', status: '试点' },
    records: [{ key: 'handoff', title: '员工交接结果', kind: 'result', content: '交接完成，不重复已完成任务。<script>alert(1)</script>', source: { label: '测试来源', sha256: hash(bytes) } }],
    artifacts: [{ name: '交接说明.txt', mediaType: 'text/plain', base64: bytes.toString('base64'), sha256: hash(bytes) }] };
}

test('数据库导入、修订、备份及恢复', async t => {
  const path = join(work, 'main.sqlite'); let db = new Store(path);
  await t.test('入库真实资料并可按中文搜索', () => {
    assert.equal(db.import(bundle()).inserted, 1); assert.equal(db.projects()[0].record_count, 1);
    assert.equal(db.records('test-project', '交接')[0].key, 'handoff'); assert.equal(db.records('test-project', '不存在').length, 0);
  });
  await t.test('同批次重试不会重复记录、附件或日志', () => {
    assert.equal(db.import(bundle()).replay, true); assert.equal(db.artifacts('test-project').length, 1); assert.equal(db.history('test-project').length, 1);
  });
  await t.test('同批次不同内容被拒绝', () => {
    const b = bundle(); b.records[0].content = '不一致'; assert.throws(() => db.import(b), e => e.status === 409);
  });
  await t.test('新批次相同内容沿用原记录', () => {
    const receipt = db.import(bundle('second')); assert.equal(receipt.unchanged, 1); assert.equal(receipt.artifactsAdded, 0);
  });
  await t.test('资料更新产生修订并保留旧正文', () => {
    const b = bundle('revision'); b.records[0].content = '第二版，原始交接不重跑';
    assert.equal(db.import(b).revised, 1); assert.equal(db.records('test-project')[0].revision, 2);
    assert.equal(db.db.prepare('SELECT COUNT(*) AS n FROM records').get().n, 2);
  });
  await t.test('校验失败整包拒绝，不留下半个项目', () => {
    const b = bundle('bad-hash'); b.project.id = 'rejected-project'; b.artifacts[0].sha256 = '0'.repeat(64);
    assert.throws(() => db.import(b)); assert.equal(db.projects().length, 1);
  });
  await t.test('禁止路径穿越、脚本附件和未知字段', () => {
    for (const name of ['../secret.txt', 'C:\\secret.txt', '.env', 'run.js', 'x/xx.txt']) {
      const b = bundle('bad-path'); b.artifacts[0].name = name; assert.throws(() => db.import(b));
    }
    const b = bundle('extra'); b.execute = 'cmd'; assert.throws(() => db.import(b));
  });
  await t.test('搜索参数不执行SQL', () => {
    assert.equal(db.records('test-project', "' OR 1=1 --").length, 0); assert.equal(db.projects().length, 1);
  });
  await t.test('原始附件下载字节校验一致', () => {
    const a = db.artifacts('test-project')[0]; assert.equal(hash(db.artifact('test-project', a.id).bytes), a.sha256);
  });
  await t.test('关闭和重新打开数据库后记录不丢失', () => {
    db.close(); db = new Store(path); assert.equal(db.records('test-project')[0].revision, 2);
  });
  await t.test('在线数据库备份可在独立目录重新打开，含历史版本', async () => {
    const target = join(work, 'backup.sqlite'); await backup(db.db, target);
    const restored = new Store(target);
    assert.equal(restored.records('test-project')[0].revision, 2);
    assert.equal(restored.db.prepare('SELECT COUNT(*) AS n FROM records').get().n, 2);
    assert.equal(restored.history('test-project').length, 3); restored.close();
  });
  await t.test('项目导出可导入空库，保留当前正文及附件', () => {
    const fresh = new Store(join(work, 'export-restore.sqlite')); const exported = db.export('test-project');
    fresh.import(exported); assert.equal(fresh.records('test-project')[0].content, db.records('test-project')[0].content);
    assert.equal(fresh.artifacts('test-project')[0].sha256, db.artifacts('test-project')[0].sha256); fresh.close();
  });
  db.close();
});

test('真实HTTP接口与访问边界', async t => {
  const allowedPorts = [], { server, store } = makeServer({ database: join(work, 'http.sqlite'), allowedPorts });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const port = server.address().port; allowedPorts.push(port); const base = `http://127.0.0.1:${port}`;
  const post = (data, origin = base, contentType = 'application/json') => fetch(`${base}/api/import`, { method: 'POST', headers: { 'Content-Type': contentType, ...(origin ? { Origin: origin } : {}) }, body: JSON.stringify(data) });
  try {
    await t.test('健康与空项目列表可读', async () => {
      assert.equal((await (await fetch(`${base}/api/health`)).json()).aiCalls, 0); assert.deepEqual((await (await fetch(`${base}/api/projects`)).json()).projects, []);
    });
    await t.test('跨站导入、缺少Origin和错误类型被拒绝', async () => {
      assert.equal((await post(bundle(), 'https://untrusted.example')).status, 403);
      assert.equal((await post(bundle(), '')).status, 403); assert.equal((await post(bundle(), base, 'text/plain')).status, 415);
    });
    await t.test('DNS重绑定Host被拒绝', async () => {
      const status = await new Promise((resolve, reject) => {
        const req = http.get(base + '/api/health', { headers: { Host: `untrusted.example:${port}` } }, res => { res.resume(); resolve(res.statusCode); }); req.on('error', reject);
      });
      assert.equal(status, 403);
    });
    await t.test('合法导入、搜索、原文附件与导出真实可用', async () => {
      assert.equal((await post(bundle())).status, 200);
      const result = await (await fetch(`${base}/api/projects/test-project`)).json(); assert.equal(result.records.length, 1);
      const bytes = Buffer.from(await (await fetch(`${base}/api/projects/test-project/artifacts/${result.artifacts[0].id}`)).arrayBuffer());
      assert.equal(hash(bytes), result.artifacts[0].sha256);
      const exportData = await (await fetch(`${base}/api/projects/test-project/export`)).json(); assert.equal(exportData.records.length, 1);
    });
    await t.test('超大请求与非法JSON被拒绝', async () => {
      assert.equal((await post({ junk: 'x'.repeat(1024 * 1024) })).status, 413);
      assert.equal((await fetch(`${base}/api/import`, { method: 'POST', headers: { Origin: base, 'Content-Type': 'application/json' }, body: '{' })).status, 400);
    });
    await t.test('不提供任意本机文件、删除接口或自动执行接口', async () => {
      for (const path of ['/data/memory.sqlite', '/.env', '/api/execute', '/api/projects/unknown']) assert.equal((await fetch(base + path)).status, 404);
      assert.equal((await fetch(`${base}/api/projects/test-project`, { method: 'DELETE' })).status, 404);
    });
    await t.test('页面限制脚本来源并使用文本渲染资料', async () => {
      const page = await fetch(base); assert.match(page.headers.get('content-security-policy'), /script-src 'self'/);
      const js = await (await fetch(`${base}/app.js`)).text(); assert.ok(!js.includes('innerHTML'));
    });
  } finally { await new Promise(resolve => { server.close(resolve); server.closeAllConnections(); }); store.close(); }
});
