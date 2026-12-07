# 小茶灵仅加载本地后端；对象存储可按接口另行注册，避免加载云 SDK。
from ._base import FileStorageInterface, StoredFile, StoredDownload, build_attachment_headers
from .local import SystemFileStorage
