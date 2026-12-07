import assert from 'node:assert/strict';
import { copyFileSync, readFileSync, mkdirSync, writeFileSync, constants } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join, resolve } from 'node:path';
import { Store, hash } from '../src/store.mjs';

const source = resolve(process.argv[2] || '');
const expectedHash = process.argv[3];
if (!expectedHash || !/^[a-f0-9]{64}$/i.test(expectedHash)) throw new Error('必须提供预期的SHA256');
assert.equal(hash(readFileSync(source)), expectedHash.toLowerCase());
const root = fileURLToPath(new URL('../reports/', import.meta.url));
const dir = join(root, `backup-restore-${Date.now()}`); mkdirSync(dir, { recursive: true });
const target = join(dir, 'restored.sqlite'); copyFileSync(source, target, constants.COPYFILE_EXCL);
const db = new Store(target);
let result;
try {
  assert.equal(db.db.prepare('PRAGMA integrity_check').get().integrity_check, 'ok');
  const projects = db.projects(); assert.ok(projects.length > 0);
  let recordCount = 0, artifactCount = 0;
  for (const p of projects) {
    recordCount += db.records(p.id).length;
    for (const a of db.artifacts(p.id)) { assert.equal(hash(db.artifact(p.id, a.id).bytes), a.sha256); artifactCount++; }
  }
  result = { verifiedAt: new Date().toISOString(), sourceSha256: expectedHash.toLowerCase(), databaseIntegrity: 'ok', projects: projects.length, records: recordCount, artifacts: artifactCount, independentRestore: true, allAttachmentHashesMatch: true };
} finally { db.close(); }
writeFileSync(join(dir, 'result.json'), JSON.stringify(result, null, 2), { flag: 'wx' });
console.log(JSON.stringify(result));
