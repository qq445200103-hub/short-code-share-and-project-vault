# 第三方源码与许可证说明

本项目包含 FileCodeBox 源码组件。

- 原作者：Lan / vastsa 及 FileCodeBox contributors。
- 原项目：https://github.com/vastsa/FileCodeBox
- 版本：2.8.3。
- 提交：3d2c8ec709e994c44936e4061638fb9d3314a340。
- GNU LGPL-3.0 原文：vendor/filecodebox/LICENSE。
- LGPL 引用的 GPL-3.0 全文：vendor/filecodebox/COPYING-GPL-3.0.txt。

core/utils.py、core/settings.py、core/logger.py、core/errors.py、core/storage/_base.py、core/storage/local.py、apps/base/file_validation.py 保留原源码；core/storage/__init__.py 改为本地后端导出。补充空 Python 包入口用于独立加载。组件以源码交付，可修改、替换并重新组合运行。

分发使用这些组件的版本时，需保留原作者、许可证、组件源码和修改说明，允许按 LGPL 修改和重新组合组件。不能仅因以网站运行便推断对外分发时无需履行义务，具体方式需对照完整条款。

新增业务代码完整附带，便于维护与重新组合。本说明不替项目所有者决定新增代码的对外商业授权。参考图由用户提供，图片版权及对外使用许可由提供者确认，本交付不另行授予其图片版权。

其余依赖按 requirements.txt 安装，许可证以各包许可为准。锁定版本不等于完成全部漏洞扫描。
