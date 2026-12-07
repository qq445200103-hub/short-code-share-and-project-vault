import { readFileSync, writeFileSync, mkdirSync, existsSync, openSync, closeSync } from 'node:fs';
import { resolve, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
import { backup } from 'node:sqlite';
import { Store, hash } from './store.mjs';

process.umask(0o077);
const root = fileURLToPath(new URL('../', import.meta.url));
const dataDir = resolve(process.env.XCL_DATA_DIR || join(root, 'data'));
const logs = join(root, 'logs'), statePath = join(dataDir, 'process.json');
const command = process.argv[2], port = Number(process.env.XCL_PORT || 3110), base = `http://127.0.0.1:${port}`;
async function health() { try { const r = await fetch(base + '/api/health', { signal: AbortSignal.timeout(1500) }); const d = await r.json(); return r.ok && d.service === 'xiaochaling-memory-server' ? d : null; } catch { return null; } }
if (command === 'start') {
  if (await health()) { console.log(JSON.stringify({ alreadyRunning: true, url: base })); }
  else {
    mkdirSync(dataDir, { recursive: true, mode: 0o700 }); mkdirSync(logs, { recursive: true, mode: 0o700 });
    const stamp = new Date().toISOString().replace(/[:.]/g, '-');
    const out = openSync(join(logs, `${stamp}.out.log`), 'wx', 0o600), err = openSync(join(logs, `${stamp}.err.log`), 'wx', 0o600);
    const env = { XCL_DATA_DIR: dataDir, XCL_PORT: String(port), XCL_ENV: process.env.XCL_ENV || '本机测试' };
    for (const key of ['PATH', 'SystemRoot', 'WINDIR', 'TEMP', 'TMP', 'LANG', 'TZ']) if (process.env[key]) env[key] = process.env[key];
    const permissionArgs = ['--permission', `--allow-fs-read=${root}`, `--allow-fs-write=${dataDir}`];
    // Node 26 restricts listening sockets; older verified Node 24 does not expose this flag.
    if (process.allowedNodeEnvironmentFlags.has('--allow-net')) permissionArgs.push('--allow-net');
    const child = spawn(process.execPath, [...permissionArgs, join(root, 'src', 'server.mjs')], { cwd: root, env, detached: true, stdio: ['ignore', out, err], windowsHide: true });
    child.on('error', e => { console.error(JSON.stringify({ startError: e.code })); process.exitCode = 1; });
    child.unref(); closeSync(out); closeSync(err);
    let ready = null;
    for (let i = 0; i < 25; i++) { await delay(200); ready = await health(); if (ready) break; }
    if (!ready) throw new Error('启动未成功，请查看本服务自己的logs目录。未关闭其他程序。');
    console.log(JSON.stringify({ started: true, url: base, version: ready.version }));
  }
} else if (command === 'stop') {
  if (!existsSync(statePath)) { console.log(JSON.stringify({ alreadyStopped: true })); }
  else {
    const state = JSON.parse(readFileSync(statePath, 'utf8'));
    if (state.port !== port) throw new Error('实例端口不符，未操作进程');
    writeFileSync(join(dataDir, 'stop-request.json'), JSON.stringify({ nonce: state.nonce }), { mode: 0o600 });
    for (let i = 0; i < 60 && existsSync(statePath); i++) await delay(200);
    if (existsSync(statePath)) throw new Error('服务未正常退出，保留现场；没有强制关闭其他进程。');
    console.log(JSON.stringify({ stopped: true }));
  }
} else if (command === 'status') {
  console.log(JSON.stringify({ health: await health() }));
} else if (command === 'backup') {
  const source = join(dataDir, 'memory.sqlite'); if (!existsSync(source)) throw new Error('数据库不存在');
  const dir = join(dataDir, 'backups'); mkdirSync(dir, { recursive: true, mode: 0o700 });
  const name = `memory-${new Date().toISOString().replace(/[:.]/g, '-')}.sqlite`, target = join(dir, name);
  if (existsSync(target)) throw new Error('备份目标已存在，禁止覆盖');
  const store = new Store(source);
  try { await backup(store.db, target); } finally { store.close(); }
  const bytes = readFileSync(target); const receipt = { file: name, bytes: bytes.length, sha256: hash(bytes), containsHistory: true, encrypted: false };
  writeFileSync(target + '.json', JSON.stringify(receipt, null, 2), { flag: 'wx', mode: 0o600 }); console.log(JSON.stringify(receipt));
} else { throw new Error('只支持 start、stop、status、backup'); }
