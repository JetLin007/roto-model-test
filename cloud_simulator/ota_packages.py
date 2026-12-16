"""OTA 包管理：扫描 ota-packages 目录、加载 manifest、构建真实下发 payload。

与 ota_simulator.py 共享同一份 ota-packages/ 数据，但本模块不依赖其全局配置，
供 cloud_simulator 复用，保证 Web UI / CLI 触发的 OTA 也能下发真实 payload。
"""

from __future__ import annotations

import json
import socket
import threading
import time
import uuid
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

# 与 ota_simulator.py 指向同一目录
OTA_PACKAGES_DIR = Path(__file__).parent / "ota-packages"


# ===========================================================================
# manifest 扫描 / 加载 / payload 构建
# ===========================================================================

def list_versions() -> list[dict]:
    """扫描可用的 OTA 版本（manifest-v*.json），返回摘要列表（供 UI 展示）."""
    versions: list[dict] = []
    for mp in sorted(OTA_PACKAGES_DIR.glob("manifest-v*.json")):
        try:
            with open(mp, "r", encoding="utf-8") as f:
                m = json.load(f)
            versions.append({
                "version": m["version"],
                "package": m.get("package", "?"),
                "size_mb": round(m.get("tarball", {}).get("size_bytes", 0) / 1024 / 1024, 1),
                "sha256": m.get("tarball", {}).get("sha256", "")[:16],
                "target_module": m.get("mqtt_payload", {}).get("target_module", "APP"),
            })
        except (json.JSONDecodeError, KeyError, OSError):
            continue
    return versions


def load_manifest(version: str) -> dict:
    """加载指定版本的 manifest 文件."""
    manifest_path = OTA_PACKAGES_DIR / f"manifest-v{version}.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    with open(manifest_path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_payload(version: str, image_base_url: str) -> dict:
    """从 manifest 构建真实的 MQTT OTA 下发 payload.

    关键：把 image_url 替换为车端可实际访问的 HTTP 地址（image_base_url + tarball 名），
    保留 manifest 中真实的 sha256 / signature / target_version，使车端能下载并校验通过。
    """
    manifest = load_manifest(version)
    payload = manifest["mqtt_payload"].copy()
    tarball_name = f"{manifest['package']}-v{manifest['version']}.tar.gz"
    base = image_base_url.rstrip("/")
    payload["image_url"] = f"{base}/{tarball_name}"
    # 生成唯一 msg_id + 新鲜时间戳（manifest 里的是打包时的旧值）
    payload["msg_id"] = f"cloud-{uuid.uuid4().hex[:12]}"
    payload["timestamp"] = int(time.time() * 1000)
    return payload


# ===========================================================================
# HTTP 文件服务器（为车端提供 tar.gz 镜像下载）
# ===========================================================================

class _OtaFileHandler(SimpleHTTPRequestHandler):
    """从 ota-packages 目录提供静态文件，禁用缓存与 keepalive（避免车端下载中断）."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(OTA_PACKAGES_DIR), **kwargs)

    def log_message(self, format, *args):  # noqa: A002 - 签名来自基类
        # 静默 HTTP 访问日志（避免刷屏）；如需调试可放开
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Connection", "close")
        super().end_headers()


def start_http_server(host: str = "0.0.0.0", port: int = 8000) -> ThreadingHTTPServer:
    """启动 HTTP 文件服务器（后台线程），返回 server 实例由调用方负责 shutdown."""
    server = ThreadingHTTPServer((host, port), _OtaFileHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


# ===========================================================================
# 本机 IP 检测（生成车端可访问的 HTTP base_url）
# ===========================================================================

def detect_local_ip() -> str:
    """自动检测本机局域网 IP（车端 RK 可访问的地址），失败回退 127.0.0.1."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"
