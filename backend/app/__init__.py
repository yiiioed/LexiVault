"""LexiVault 后端分层导览。

main.create_app 组装本地服务，account_app.create_account_app 组装独立账号服务。
api/router.py 汇总路由。api/v1 仅用于组织代码，对外保留原有 /api 路径。
core 负责配置、会话校验、中间件和异常处理，db 负责连接和数据库迁移。

以保存阅读笔记为例，按以下顺序阅读代码即可跟踪一次请求。

1. api/v1/notes.py 接收请求，schemas/documents.py 的 NoteInput 校验参数。
2. services/registry_service.py 找到工作空间，services/note_service.py 检查笔记版本并保存。
3. storage/local_files.py 原子写入 Markdown，repositories/note_repository.py 更新 SQLite 索引。
4. 路由通知订阅此工作空间的客户端。外部文件变动由 storage/watcher.py 监听。

外部文献源、PDF 下载及邮件发送实现位于 integrations。
"""
