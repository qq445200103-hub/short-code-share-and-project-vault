import assert from 'node:assert/strict';
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';
import { hash, Store } from '../src/store.mjs';

const base = process.argv[2] || 'http://localhost:3110';
const allowed = new URL(base);
if (allowed.hostname !== '127.0.0.1' || allowed.protocol !== 'http:' || !['3110', '3111'].includes(allowed.port)) throw new Error('仅允许本机或加密转发入口');
const root = fileURLToPath(new URL('../', import.meta.url));
const b = JSON.parse(readFileSync(join(root, 'sample', 'paperclip-sample.json'), 'utf8'));
async function get(path) { const r = await fetch(base + path, { signal: AbortSignal.timeout(5000) }); assert.equal(r.status, 200); return r.json(); }
const health = await get('/api/health'); assert.equal(health.service, 'xiaochaling-memory-server');
const post = async () => {
  const r = await fetch(base + '/api/import', { method: 'POST', headers: { Origin: base, 'Content-Type': 'application/json' }, body: JSON.stringify(b) });
  assert.equal(r.status, 200); return r.json();
};
const first = await post(); const repeated = await post(); assert.equal(repeated.replay, true);
const projects = await get('/api/projects'); assert.equal(projects.projects.length, 1);
const project = await get('/api/projects/paperclip-lab'); assert.equal(project.records.length, 6); assert.equal(project.artifacts.length, 2);
const matches = await get('/api/projects/paperclip-lab/records?q=' + encodeURIComponent('CMP-5')); assert.equal(matches.records.length, 2);
const checks = { importSaved: true, duplicateImportIsIdempotent: true, sixRecordsTwoAttachments: true, chineseSearch: true };
for (const a of project.artifacts) {
  const r = await fetch(`${base}/api/projects/paperclip-lab/artifacts/${a.id}`); assert.equal(r.status, 200);
  const bytes = Buffer.from(await r.arrayBuffer()); assert.equal(hash(bytes), b.artifacts.find(x => x.name === a.name).sha256);
}
checks.originalAttachmentsMatch = true;
const exported = await get('/api/projects/paperclip-lab/export');
const reportDir = join(root, 'reports', `live-${Date.now()}`); mkdirSync(reportDir, { recursive: true });
writeFileSync(join(reportDir, 'project-export.json'), JSON.stringify(exported, null, 2), { flag: 'wx' });
const restored = new Store(join(reportDir, 'restored-from-export.sqlite'));
try { restored.import(exported); assert.equal(restored.records('paperclip-lab').length, 6); assert.equal(restored.artifacts('paperclip-lab').length, 2); } finally { restored.close(); }
checks.exportRestoresToIndependentDatabase = true;
const result = { at: new Date().toISOString(), base, environment: health.environment, firstImport: first, checks, aiCalls: 0, fullCodexImport: false };
writeFileSync(join(reportDir, 'result.json'), JSON.stringify(result, null, 2), { flag: 'wx' });
console.log(JSON.stringify(result));
