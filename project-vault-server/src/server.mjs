import http from 'node:http';
import { readFileSync, mkdirSync, writeFileSync, existsSync, readFileSync as read, unlinkSync, chmodSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { resolve, join } from 'node:path';
import { randomUUID } from 'node:crypto';
import { Store, InputError, VERSION } from './store.mjs';

const publicDir = fileURLToPath(new URL('../public/', import.meta.url));
const assets = new Map([['/', ['index.html', 'text/html; charset=utf-8']], ['/app.js', ['app.js', 'text/javascript; charset=utf-8']], ['/style.css', ['style.css', 'text/css; charset=utf-8']]]);
const MAX_BODY = 1024 * 1024;
export function makeServer({ database, allowedPorts, environment = '本机测试' }) {
  const store = new Store(database);
  const server = http.createServer(async (req, res) => {
    const requestId = randomUUID();
    const headers = { 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store',
      'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'none'" };
    const send = (status, body, type = 'application/json; charset=utf-8', extra = {}) => {
      res.writeHead(status, { ...headers, 'Content-Type': type, ...extra });
      res.end(Buffer.isBuffer(body) ? body : type.startsWith('application/json') ? JSON.stringify(body) : body);
    };
    try {
      if (!['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(req.socket.remoteAddress)) throw new InputError('仅允许回环连接', 403);
      const hosts = allowedPorts.flatMap(p => [`127.0.0.1:${p}`, `localhost:${p}`]);
      if (!hosts.includes(req.headers.host)) throw new InputError('访问地址不受信任', 403);
      if (req.headers.origin && !hosts.some(h => req.headers.origin === `http://${h}`)) throw new InputError('拒绝来自其他网站的请求', 403);
      if (req.headers['sec-fetch-site'] === 'cross-site') throw new InputError('拒绝跨站请求', 403);
      const url = new URL(req.url, `http://${req.headers.host}`);
      if (req.method === 'GET' && assets.has(url.pathname)) {
        const [name, type] = assets.get(url.pathname); return send(200, readFileSync(join(publicDir, name)), type);
      }
      if (req.method === 'GET' && url.pathname === '/api/health') return send(200, { ok: true, service: 'xiaochaling-memory-server', version: VERSION, schemaVersion: 1, environment, aiCalls: 0, publicAccess: false });
      if (req.method === 'GET' && url.pathname === '/api/projects') return send(200, { projects: store.projects() });
      if (req.method === 'POST' && url.pathname === '/api/import') {
        if (!req.headers.origin) throw new InputError('导入请求必须声明本站Origin', 403);
        if (req.headers['content-type']?.split(';')[0].trim() !== 'application/json') throw new InputError('请使用JSON资料包', 415);
        let length = 0, chunks = [];
        for await (const chunk of req) {
          length += chunk.length; if (length > MAX_BODY) throw new InputError('资料包不能超过1MB', 413); chunks.push(chunk);
        }
        let body;
        try { body = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { throw new InputError('资料包不是有效的JSON'); }
        return send(200, store.import(body));
      }
      const m = url.pathname.match(/^\/api\/projects\/([a-z0-9_-]+)(?:\/(records|artifacts|history|export)(?:\/([a-f0-9-]+))?)?$/);
      if (req.method === 'GET' && m) {
        const [, projectId, action, artifactId] = m;
        if (action === 'records') return send(200, { records: store.records(projectId, url.searchParams.get('q') ?? '') });
        if (action === 'history') return send(200, { history: store.history(projectId) });
        if (action === 'artifacts' && artifactId) {
          const a = store.artifact(projectId, artifactId);
          return send(200, Buffer.from(a.bytes), 'application/octet-stream', { 'Content-Disposition': `attachment; filename="attachment.txt"; filename*=UTF-8''${encodeURIComponent(a.name)}`, 'X-Artifact-SHA256': a.sha256 });
        }
        if (action === 'export') return send(200, store.export(projectId), 'application/json; charset=utf-8', { 'Content-Disposition': `attachment; filename="${projectId}-export.json"` });
        if (!action) return send(200, { project: store.requireProject(projectId), records: store.records(projectId), artifacts: store.artifacts(projectId), history: store.history(projectId) });
      }
      throw new InputError('没有这个页面或操作', 404);
    } catch (error) {
      const status = error instanceof InputError ? error.status : 500;
      if (status === 500) console.error(JSON.stringify({ event: 'request_error', requestId, name: error.name, code: error.code ?? null }));
      if (!res.headersSent) send(status, { error: status === 500 ? '服务暂时出错，请保留请求编号查看日志' : error.message, requestId });
    }
  });
  server.requestTimeout = 15000; server.headersTimeout = 10000;
  return { server, store };
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  process.umask(0o077);
  const dataDir = resolve(process.env.XCL_DATA_DIR || fileURLToPath(new URL('../data', import.meta.url)));
  const port = Number(process.env.XCL_PORT || 3110);
  const allowedPorts = [...new Set([port, 3111])];
  if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('端口设置错误');
  mkdirSync(dataDir, { recursive: true, mode: 0o700 });
  const statePath = join(dataDir, 'process.json'), stopPath = join(dataDir, 'stop-request.json');
  const { server, store } = makeServer({ database: join(dataDir, 'memory.sqlite'), allowedPorts, environment: process.env.XCL_ENV || '本机测试' });
  const nonce = randomUUID();
  let closing = false;
  function close() {
    if (closing) return; closing = true; clearInterval(watcher);
    server.close(() => {
      store.close();
      try { if (JSON.parse(read(statePath, 'utf8')).nonce === nonce) unlinkSync(statePath); } catch {}
      console.log(JSON.stringify({ event: 'stopped', exitCode: 0 }));
      process.exitCode = 0;
    });
  }
  const watcher = setInterval(() => {
    try {
      if (existsSync(stopPath) && JSON.parse(read(stopPath, 'utf8')).nonce === nonce) { unlinkSync(stopPath); close(); }
    } catch {}
  }, 600).unref();
  process.on('SIGINT', close); process.on('SIGTERM', close);
  server.on('error', error => { clearInterval(watcher); store.close(); console.error(JSON.stringify({ event: 'startup_error', code: error.code })); process.exitCode = 1; });
  server.listen(port, '127.0.0.1', () => {
    writeFileSync(statePath, JSON.stringify({ pid: process.pid, nonce, port, startedAt: new Date().toISOString() }), { mode: 0o600 });
    try { chmodSync(join(dataDir, 'memory.sqlite'), 0o600); } catch {}
    console.log(JSON.stringify({ event: 'ready', version: VERSION, port, host: '127.0.0.1' }));
  });
}
