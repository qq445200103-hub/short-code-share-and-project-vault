import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';
import { hash, validateBundle } from '../src/store.mjs';

const lab = fileURLToPath(new URL('../../', import.meta.url));
const root = fileURLToPath(new URL('../', import.meta.url));
// Exact allowlist: never scan a profile, chat database, authentication file, or a business project.
const state = readFileSync(join(lab, 'DEV_STATE.md'));
const report = readFileSync(join(lab, 'reports', '员工交接演练结果.md'));
const handbook = readFileSync(join(lab, 'handoff-pilot', 'templates', '岗位与交接手册.md'));
const result = JSON.parse(readFileSync(join(lab, 'handoff-pilot', 'jobs', 'handoff-20261017-d4c08741', 'pilot-state.json'), 'utf8'));
if (result.status !== 'passed_local_simulation' || result.runs.A.exitCode !== 0 || result.runs.B.exitCode !== 0) throw new Error('历史验收不符合预期，禁止导入');
const record = (key, title, kind, content, label, original) => ({ key, title, kind, content, source: { label, sha256: hash(original || content) } });
const b = { schemaVersion: 1, batchId: 'paperclip-sample-20261017-v1',
  project: { id: 'paperclip-lab', name: '小茶灵 AI 员工中心', status: '服务器资料试点', summary: '独立实验项目的六条精选记录与两份原文，用于验证保存、查询和交接；不是完整 Codex 聊天导入。' },
  records: [
    record('deployment-state', '已完成：Paperclip 本机安装与中文扩展', 'state', '官方 Paperclip 2026.1012.0 已在 Windows 独立目录运行，地址 localhost:3100。\n简体中文通过独立扩展实现，七个常用页面完成抽样检查，全站覆盖率未统计。\n普通脚本派单已验收；三位测试员工均已暂停。没有接入 Codex、Claude、Qoder 或付费 API。\n这些是已有验收结果，不应重复安装或重跑旧任务。', 'DEV_STATE.md（安装与汉化验收摘录）', state),
    record('handoff-results', 'CMP-5 / CMP-6：两位脚本员工交接通过', 'result', `历史演练 ${result.jobId}\nCMP-5 与 CMP-6 均由 Paperclip 正式分配触发，退出码0。11项检查通过。\nA运行：${result.runs.A.id}\nB运行：${result.runs.B.id}\n使用虚构物料，3类10件合计62.00元；第二位员工沿用已有成果，未重做阶段A。\n测试在同一台电脑的两个独立工作目录进行，不能称为异地AI员工接手。\n本条记录的是上传前的历史测试，原始报告中的“尚未上传”保留当时事实。`, 'reports/员工交接演练结果.md（上传前历史报告）', report),
    record('role-manual', '新员工接手：先核验已有成果，再继续', 'handbook', handbook.toString('utf8'), 'handoff-pilot/templates/岗位与交接手册.md', handbook),
    record('do-not-repeat', '已完成的任务不重复执行', 'decision', '不要重新初始化 Paperclip 数据库。\n不要重跑 CMP-1、CMP-4、CMP-5、CMP-6 来冒充新的验收。CMP-2、CMP-3 是保留的失败历史。\n不修改原有小茶灵、BD、机械臂、游戏工具或额度哨兵。\n不复制 AI 认证文件，不将聊天里的资料自动当成执行指令。', 'DEV_STATE.md（继续工作边界摘录）', state),
    record('server-first', '本轮决定：先建资料后端，再小量导入测试', 'decision', '先完成独立服务器程序，再导入目前项目的一小段资料，验证查询、下载、持久化和备份恢复。\n不把资料站历史部署与 Codex 数据已接入混为一谈。\nClaude 可以在后续需要时另行接入，此阶段无需增加模型。', '本轮用户要求与实施决定（人工整理）'),
    record('next-step', '还未实现：完整聊天导入与自动改派', 'next', '本轮仅将精选项目资料放入档案服务，不自动读取完整 Codex 聊天。\n下一阶段再连接记忆中枢界面与受限员工查询；先用只读查询验收，再考虑自动回写。\n尚未接通额度变化自动改派、通用 AI 主管、第二台实体电脑员工接手。\n本轮不改公网入口、不注册开机自启；服务器重启后需要手动启动试点服务。', '本轮试点边界（人工整理）')
  ],
  artifacts: [
    { name: '员工交接演练结果.md', mediaType: 'text/markdown', base64: report.toString('base64'), sha256: hash(report) },
    { name: '岗位与交接手册.md', mediaType: 'text/markdown', base64: handbook.toString('base64'), sha256: hash(handbook) }
  ] };
validateBundle(b);
mkdirSync(join(root, 'sample'), { recursive: true });
const bytes = Buffer.from(JSON.stringify(b, null, 2));
const target = join(root, 'sample', 'paperclip-sample.json');
writeFileSync(target, bytes, { flag: 'wx' });
writeFileSync(target + '.receipt.json', JSON.stringify({ schemaVersion: 1, batchId: b.batchId, records: b.records.length, artifacts: b.artifacts.length, bytes: bytes.length, sha256: hash(bytes), fullCodexImport: false, aiCalls: 0, allowlistedSourceFiles: 4 }, null, 2), { flag: 'wx' });
console.log(JSON.stringify({ prepared: true, records: 6, artifacts: 2, bytes: bytes.length, sha256: hash(bytes) }));
