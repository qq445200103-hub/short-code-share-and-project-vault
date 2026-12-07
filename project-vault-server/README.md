# 小茶灵项目记忆档案服务 V0.1

真实 SQLite 后端与中文管理页。只保存明确导入的项目记录及文本附件，不读取完整 Codex 聊天，不调用模型，不执行资料中的指令。与现有记忆中枢 UI 演示、Paperclip、工具集项目独立。

## 运行约束

- 已验证运行时：Windows Node 26.3.0；服务器使用既有 `/opt/node-v24.18.0-linux-x64/bin/node`，不修改系统 Node。
- 不需要 npm 安装；仅使用 Node 内置 HTTP、SQLite、文件及加密模块。SQLite 模块仍是 release candidate，小范围试点使用，未宣称高并发生产验收。
- 普通用户运行，固定绑定 `localhost:3110`。服务器通过已有 SSH 访问控制，再转发到本机 `localhost:3111`；没有新公网网页入口。
- 运行进程有 Node 文件权限约束：仅本目录可读、data 可写、禁止子进程。Node 26 需 allow-net 才能监听；这不是操作系统级网络沙箱。程序固定监听回环，不访问外网。
- 控制程序只用匹配 nonce 的停止文件让本服务退出，不按进程名批量关闭 Node。
- 不注册系统服务、计划任务或开机自启。未改网站、防火墙、VPN、模型认证和业务项目。

## 程序操作

```text
node src/control.mjs start
node src/control.mjs status
node src/control.mjs backup
node src/control.mjs stop
node --test test/server.test.mjs
```

数据是 `data/memory.sqlite` 和 SQLite 管理的 WAL 文件。运行中不要直接复制数据库；使用 backup 创建一致性快照。完整 SQLite 备份包含历史修订、导入记录和附件原文。网页“导出本项目”是可重新导入的 JSON，只含当前项目最新版记录和附件，不含完整历史。

项目记录按编号修订，旧版本留存；相同批次重传返回原回执；同批次不同内容返回409。试点每包1MB以内，最多64条记录、16个 UTF-8 的 `.md/.txt/.json` 附件，各128000字节以内。附件放数据库 BLOB 中，避免遗漏独立文件。

## API

GET `/api/health`、`/api/projects`、`/api/projects/:id`、`/api/projects/:id/records?q=关键词`、`/api/projects/:id/history`、`/api/projects/:id/artifacts/:id`、`/api/projects/:id/export`。

POST `/api/import`：application/json，必须附本站 Origin；资料包协议见 `sample/paperclip-sample.json`。仅接收白名单字段和文件类型，附件 SHA256 不符整包拒绝；全包在数据库事务内提交。资料永远当文本渲染，禁止脚本执行与 arbitrary path 读取。未实现删除和员工执行接口。

## 试点范围与限制

服务器是个人资料试点，没有多用户账号、角色权限、HTTPS 公网门户、自动同步、自动异地备份或员工自动读取。SSH 是当前访问边界；本机及服务器其他有回环访问能力的程序仍可能访问 API，不应存密码、密钥或敏感业务资料。本试点不改变现有 SSH 账号配置。

当前检索是中文子串搜索，没有语义/向量检索，不调用 Embedding API。模型调用计数0指本服务没有模型代码，不代表开发对话不消耗订阅额度。项目摘要是人工精选，不代表所有聊天已接入。

服务器存储未压缩、未做应用层加密。SSH 传输加密；备份和 JSON 不等于加密。服务器也可能故障，应保留异地备份及独立 SSH 访问恢复方法。不要公开分享备份。

后续先将记忆中枢界面的搜索页接到只读 API，再给一位受限脚本员工做查询验收；之后才评估 AI 员工、额度事件改派和真实换机。Claude 可后加。

技术依据：[Node SQLite](https://nodejs.org/api/sqlite.html)、[Node HTTP](https://nodejs.org/api/http.html)。
