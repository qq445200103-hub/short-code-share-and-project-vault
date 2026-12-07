const $ = id => document.getElementById(id);
const labels = { state: '项目状态', decision: '决定', result: '验收结果', handbook: '接手手册', next: '下一步' };
let projectId = '', records = [], activeKey = '', kind = '';
function element(tag, content, className) { const el = document.createElement(tag); if (content !== undefined) el.textContent = content; if (className) el.className = className; return el; }
function message(value, error = false) { $('message').textContent = value; $('message').className = error ? 'error' : ''; }
async function api(path, options) {
  const response = await fetch(path, options); const data = await response.json();
  if (!response.ok) throw new Error(data.error || '暂时无法连接资料服务'); return data;
}
const time = value => new Date(value).toLocaleString('zh-CN', { hour12: false });
function showRecord(record) {
  activeKey = record.key;
  $('record-kind').textContent = labels[record.kind]; $('record-revision').textContent = `版本 ${record.revision}`;
  $('record-title').textContent = record.title; $('record-content').textContent = record.content;
  $('record-source').textContent = `来源：${record.source_label}\n原文指纹：${record.source_sha}\n入库时间：${time(record.created_at)}`;
}
function renderRecords() {
  const visible = records.filter(r => !kind || r.kind === kind); $('records').replaceChildren();
  $('result-count').textContent = `${visible.length} 条`;
  if (!visible.length) {
    $('records').append(element('p', '没有找到相符记录。试试“交接”“额度”或清空搜索。', 'empty-results'));
    $('record-title').textContent = '没有相符记录'; $('record-content').textContent = ''; $('record-source').textContent = '';
    $('record-kind').textContent = '搜索结果'; $('record-revision').textContent = ''; return;
  }
  const selected = visible.find(r => r.key === activeKey) || visible[0]; showRecord(selected);
  for (const r of visible) {
    const b = element('button', undefined, `record${r.key === activeKey ? ' active' : ''}`); b.type = 'button';
    const row = element('div', undefined, 'record-top'); row.append(element('span', labels[r.kind]), element('span', `V${r.revision}`));
    b.append(row, element('strong', r.title), element('small', r.content.replace(/\n/g, ' ')));
    b.addEventListener('click', () => { activeKey = r.key; renderRecords(); }); $('records').append(b);
  }
}
async function openProject(id) {
  projectId = id; const data = await api(`/api/projects/${id}`); records = data.records; activeKey = '';
  $('project-view').hidden = false; $('empty').hidden = true;
  $('project-name').textContent = data.project.name; $('project-summary').textContent = data.project.summary;
  $('record-count').textContent = records.length; $('file-count').textContent = data.artifacts.length;
  $('updated').textContent = `项目更新于 ${time(data.project.updated_at)}`;
  $('export').href = `/api/projects/${id}/export`; $('export').classList.remove('disabled'); $('export').setAttribute('aria-disabled', 'false');
  $('artifacts').replaceChildren();
  for (const a of data.artifacts) {
    const link = element('a', a.name, 'attachment'); link.href = `/api/projects/${id}/artifacts/${a.id}`;
    link.append(element('small', `${(a.size / 1024).toFixed(1)} KB · SHA256 ${a.sha256.slice(0, 16)}…`)); $('artifacts').append(link);
  }
  if (!data.artifacts.length) $('artifacts').append(element('p', '暂无附件', 'empty-results'));
  $('history').replaceChildren();
  for (const h of data.history) {
    const receipt = JSON.parse(h.detail), row = element('div', `入库 ${receipt.inserted} 条 · 更新 ${receipt.revised} 条 · 附件 ${receipt.artifactsAdded} 份`, 'history-item');
    row.append(element('small', `${time(h.created_at)} · ${receipt.batchId}`)); $('history').append(row);
  }
  document.querySelectorAll('.project-button').forEach(b => b.classList.toggle('selected', b.dataset.id === id));
  $('search').value = ''; kind = ''; document.querySelectorAll('[data-kind]').forEach(b => b.classList.toggle('active', !b.dataset.kind)); renderRecords();
}
async function refresh() {
  const health = await api('/api/health'); $('connection').textContent = `${health.environment} · 已连接`;
  const { projects } = await api('/api/projects'); $('projects').replaceChildren();
  for (const p of projects) {
    const b = element('button', p.name, 'project-button'); b.dataset.id = p.id;
    b.append(element('small', `${p.record_count} 条记录 / ${p.artifact_count} 份附件`)); b.addEventListener('click', () => openProject(p.id).catch(e => message(e.message, true))); $('projects').append(b);
  }
  if (projects.length) await openProject(projects.some(p => p.id === projectId) ? projectId : projects[0].id);
  else { $('empty').hidden = false; $('project-view').hidden = true; }
}
$('search-form').addEventListener('submit', async event => {
  event.preventDefault(); if (!projectId) return;
  try { records = (await api(`/api/projects/${projectId}/records?q=${encodeURIComponent($('search').value.trim())}`)).records; activeKey = ''; renderRecords(); }
  catch (e) { message(e.message, true); }
});
document.querySelectorAll('[data-kind]').forEach(b => b.addEventListener('click', () => {
  kind = b.dataset.kind; document.querySelectorAll('[data-kind]').forEach(t => t.classList.toggle('active', t === b)); renderRecords();
}));
$('import').addEventListener('click', () => $('file').click());
$('file').addEventListener('change', async () => {
  const file = $('file').files[0]; if (!file) return;
  $('import').disabled = true;
  try {
    if (file.size > 1024 * 1024) throw new Error('资料包不能超过1MB');
    const payload = JSON.parse(await file.text());
    const result = await api('/api/import', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    projectId = result.projectId; await refresh();
    message(result.replay ? '这份资料已经入库，未重复创建记录。' : `入库成功：新增${result.inserted}条，更新${result.revised}条，附件${result.artifactsAdded}份。`);
  } catch (e) { message(`导入未完成：${e.message}`, true); }
  finally { $('import').disabled = false; $('file').value = ''; }
});
refresh().catch(e => { $('connection').textContent = '连接未成功'; message(`无法读取资料：${e.message}。请检查加密连接是否开启。`, true); });
