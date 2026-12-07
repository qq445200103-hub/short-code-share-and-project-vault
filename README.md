# Short-Code Resource Share & Project Vault Server

> 对应备选清单编号：**30**（小茶灵工具集 V1 + 云端项目资料库 V0.1.0 两个相邻服务端原型）

## 简介 / Overview
1. **`short-code-share/`（固定短码资源管理原型）**：支持用户注册登录、固定号码资源空间、上传下载、资源审核、期限冻结与 30 天续期防重逻辑（部分底层存储/校验设计参考开源项目 FileCodeBox，详见 `short-code-share/THIRD_PARTY.md`）。
2. **`project-vault-server/`（项目事实资料库原型）**：轻量 Node.js 事实与附件存储试点服务，支持精选记录写入、防重复导入、摘要校验、导出与备份恢复。

## 脱敏说明
- 已清空真实 SQLite 数据库、私有项目原文附件、服务器私密连接脚本与备份目录，仅保留可运行的干净源码与示例数据。
