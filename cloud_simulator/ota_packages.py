"""OTA 包管理：扫描 ota-packages 目录、加载 manifest、构建真实下发 payload。

与 ota_simulator.py 共享同一份 ota-packages/ 数据，但本模块不依赖其全局配置，
供 cloud_simulator 复用，保证 Web UI / CLI 触发的 OTA 也能下发真实 payload。
"""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import threading
import time
import uuid
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

# 与 ota_simulator.py 指向同一目录
OTA_PACKAGES_DIR = Path(__file__).parent / "ota-packages"

# 底盘固件文件后缀（STM32 .bin 直接由 RK 下载后经 RS485 YMODEM 烧录）
CHASSIS_FW_SUFFIXES = (".bin", ".hex")

# Ed25519 签名密钥（与 APP manifest 同一对密钥）
ED25519_PRIV_KEY = OTA_PACKAGES_DIR / "ed25519_priv.pem"
ED25519_PUB_KEY = OTA_PACKAGES_DIR / "ed25519_pub.pem"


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


# ===========================================================================
# 底盘固件（CHASSIS）：直接扫描 ota-packages/*.bin，免 manifest
# ===========================================================================

def _sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    """计算文件 sha256（流式，适配大固件）."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            buf = f.read(chunk)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def _ed25519_sign_file(path: Path) -> str:
    """用 ed25519_priv.pem 对固件文件内容签名，返回 base64(64字节).

    与 APP manifest 的 signature_base64 格式一致：Ed25519 签名固定 64 字节，base64 编码。
    私钥读取失败时回退到占位串，避免阻断下发流程。
    """
    try:
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        priv = load_pem_private_key(ED25519_PRIV_KEY.read_bytes(), password=None)
        # 流式读文件并签名（Ed25519 需一次性喂入全部数据）
        data = path.read_bytes()
        raw_sig = priv.sign(data)
        return base64.b64encode(raw_sig).decode("ascii")
    except Exception as e:
        logger_warning = f"Ed25519 签名失败({e})，回退占位串"
        import logging
        logging.getLogger(__name__).warning(logger_warning)
        return "MEQCIF"


def list_chassis_firmwares() -> list[dict]:
    """扫描可用的底盘固件版本（供 UI 下拉）.

    优先读取预生成的 manifest-chassis-v*.json（生产模式：离线打包机签名），
    缺失时回退到实时扫描 .bin（开发模式：现场签名）。

    每个条目：{ filename, version, size_mb, sha256, sha256_short, signature, source }
    source: "manifest" = 预生成 | "live" = 实时扫描
    """
    import re

    out: list[dict] = []

    # 1) 优先：预生成的 manifest
    for mp in sorted(OTA_PACKAGES_DIR.glob("manifest-chassis-v*.json")):
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
            fw = m.get("firmware", {})
            out.append({
                "filename": fw.get("filename", "?"),
                "version": m.get("version", "?"),
                "size_mb": round(fw.get("size_bytes", 0) / 1048576, 2),
                "sha256": fw.get("sha256", ""),
                "sha256_short": fw.get("sha256", "")[:16],
                "signature": fw.get("signature_base64", ""),
                "target_model": m.get("target_model", "STM32G474"),
                "source": "manifest",
            })
        except (json.JSONDecodeError, OSError):
            continue

    # 2) 回退：实时扫描 .bin 文件（无 manifest 时）
    manifest_filenames = {item["filename"] for item in out}
    for p in sorted(OTA_PACKAGES_DIR.iterdir()):
        if not p.is_file() or p.suffix.lower() not in CHASSIS_FW_SUFFIXES:
            continue
        if p.name in manifest_filenames:
            continue  # 已有预生成 manifest，跳过实时扫描
        m = re.search(r"[vV](\d+(?:\.\d+){0,3})", p.name)
        version = m.group(1) if m else p.stem
        try:
            size_bytes = p.stat().st_size
            sha256 = _sha256_file(p)
        except OSError:
            continue
        out.append({
            "filename": p.name,
            "version": version,
            "size_mb": round(size_bytes / 1048576, 2),
            "sha256": sha256,
            "sha256_short": sha256[:16],
            "signature": "",  # 实时模式下 payload 构建时再算
            "target_model": "STM32G474",
            "source": "live",
        })
    return out


def _load_chassis_manifest(filename: str) -> dict | None:
    """根据固件文件名查找对应的预生成 manifest-chassis-v*.json.

    通过扫描所有 manifest，匹配 firmware.filename 字段。
    找不到返回 None（调用方回退到实时计算）。
    """
    for mp in sorted(OTA_PACKAGES_DIR.glob("manifest-chassis-v*.json")):
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
            if m.get("firmware", {}).get("filename") == filename:
                return m
        except (json.JSONDecodeError, OSError):
            continue
    return None


def build_chassis_payload(
    filename: str,
    image_base_url: str,
    target_model: str = "STM32G474",
    target_version: str | None = None,
    signature: str | None = None,
    ota_task_id: str | None = None,
) -> dict:
    """构建 ota/chassis/version payload.

    优先使用预生成 manifest（生产模式）：
      - sha256 / signature 直接读 manifest（离线打包时已用私钥签好）
      - 云端不持有私钥，下发链路只做数据库读取

    回退到实时计算（开发模式）：
      - 用 ed25519_priv.pem 现场签名（仅用于本地联调）
    """
    fw_path = OTA_PACKAGES_DIR / filename
    if not fw_path.exists():
        raise FileNotFoundError(f"底盘固件不存在: {fw_path}")
    if fw_path.suffix.lower() not in CHASSIS_FW_SUFFIXES:
        raise ValueError(f"不是底盘固件文件: {filename}")

    import re

    # 优先查预生成 manifest
    manifest = _load_chassis_manifest(filename)
    if manifest:
        fw_meta = manifest.get("firmware", {})
        mqtt_meta = manifest.get("mqtt_payload", {})
        sha256 = fw_meta.get("sha256", _sha256_file(fw_path))
        sig = signature or fw_meta.get("signature_base64") or _ed25519_sign_file(fw_path)
        if target_version is None:
            target_version = mqtt_meta.get("target_version") or manifest.get("version")
        if target_model == "STM32G474" and mqtt_meta.get("target_model"):
            target_model = mqtt_meta["target_model"]
    else:
        # 回退：实时计算（开发模式）
        sha256 = _sha256_file(fw_path)
        sig = signature or _ed25519_sign_file(fw_path)
        if target_version is None:
            m = re.search(r"[vV](\d+(?:\.\d+){0,3})", filename)
            target_version = m.group(1) if m else fw_path.stem

    base = image_base_url.rstrip("/")
    payload = {
        "msg_id": f"cloud-{uuid.uuid4().hex[:12]}",
        "timestamp": int(time.time() * 1000),
        "ota_task_id": ota_task_id or f"OTA-CH-{uuid.uuid4().hex[:6].upper()}",
        "target_module": "CHASSIS",
        "target_model": target_model,
        "target_version": target_version,
        "firmware_url": f"{base}/{filename}",
        "sha256": sha256,
        "signature": sig,
    }
    return payload
