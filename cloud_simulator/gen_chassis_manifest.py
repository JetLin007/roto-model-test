"""底盘 OTA 离线打包脚本（生产模式）.

用法（在隔离开发机上运行，私钥不联网）:

    # 单个固件打包
    python -m cloud_simulator.gen_chassis_manifest roto_sales_chassis_app_v1.0.2.bin

    # 指定 CDN base_url（生产环境）
    python -m cloud_simulator.gen_chassis_manifest roto_sales_chassis_app_v1.0.2.bin \
        --base-url https://cdn.prod.com/ota/chassis

    # 批量打包 firmware/ 目录下所有 .bin
    python -m cloud_simulator.gen_chassis_manifest --batch firmware/

产出:
    ota-packages/manifest-chassis-v<version>.json
        预生成的元数据（sha256 + 真实 Ed25519 签名 + firmware_url）

设计原则:
    - 私钥仅在本脚本执行时本地读取，不出现在下发链路
    - 生成的 manifest 是只读的发布凭据，云端后台只持有公钥
    - 与 APP OTA 的 manifest-v*.json 格式对齐
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sys
import time
from pathlib import Path

from .ota_packages import OTA_PACKAGES_DIR, ED25519_PRIV_KEY, CHASSIS_FW_SUFFIXES


def _sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            buf = f.read(chunk)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def _ed25519_sign(data: bytes) -> str:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    priv = load_pem_private_key(ED25519_PRIV_KEY.read_bytes(), password=None)
    return base64.b64encode(priv.sign(data)).decode("ascii")


def _infer_version(filename: str) -> str:
    m = re.search(r"[vV](\d+(?:\.\d+){0,3})", filename)
    return m.group(1) if m else Path(filename).stem


def build_manifest(
    fw_path: Path,
    base_url: str,
    target_model: str = "STM32G474",
) -> dict:
    """对单个固件做离线打包，返回 manifest dict."""
    if not fw_path.exists():
        raise FileNotFoundError(f"固件不存在: {fw_path}")
    if fw_path.suffix.lower() not in CHASSIS_FW_SUFFIXES:
        raise ValueError(f"不是底盘固件: {fw_path.name}")

    data = fw_path.read_bytes()
    version = _infer_version(fw_path.name)
    sha256 = hashlib.sha256(data).hexdigest()
    signature = _ed25519_sign(data)

    base = base_url.rstrip("/")
    return {
        "package": "roto-cart-chassis",
        "version": version,
        "created_at": int(time.time()),
        "target_module": "CHASSIS",
        "target_model": target_model,
        "firmware": {
            "filename": fw_path.name,
            "size_bytes": len(data),
            "sha256": sha256,
            "signature_base64": signature,
        },
        "mqtt_payload": {
            "target_module": "CHASSIS",
            "target_model": target_model,
            "target_version": version,
            "firmware_url": f"{base}/{fw_path.name}",
            "sha256": sha256,
            "signature": signature,
        },
    }


def pack_one(
    fw_path: Path,
    base_url: str,
    target_model: str,
    out_dir: Path = OTA_PACKAGES_DIR,
) -> Path:
    manifest = build_manifest(fw_path, base_url, target_model)
    out_path = out_dir / f"manifest-chassis-v{manifest['version']}.json"
    out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"✓ 已生成 {out_path.name}")
    print(f"  version:     {manifest['version']}")
    print(f"  size:        {manifest['firmware']['size_bytes']} bytes")
    print(f"  sha256:      {manifest['firmware']['sha256'][:32]}...")
    print(f"  signature:   {manifest['firmware']['signature_base64'][:32]}...")
    print(f"  firmware_url:{manifest['mqtt_payload']['firmware_url']}")
    return out_path


def main() -> None:
    ap = argparse.ArgumentParser(description="底盘 OTA 离线打包脚本")
    ap.add_argument("firmware", nargs="?", help="单个 .bin/.hex 固件文件路径")
    ap.add_argument("--batch", help="批量打包目录下所有 .bin/.hex")
    ap.add_argument("--base-url", default="http://192.168.0.80:8000",
                    help="固件下载 base_url（生产填 CDN 地址）")
    ap.add_argument("--target-model", default="STM32G474",
                    help="底盘 MCU 型号（默认 STM32G474）")
    args = ap.parse_args()

    if not ED25519_PRIV_KEY.exists():
        print(f"✗ 私钥不存在: {ED25519_PRIV_KEY}", file=sys.stderr)
        sys.exit(1)

    if args.batch:
        src = Path(args.batch)
        if not src.is_dir():
            print(f"✗ --batch 不是目录: {src}", file=sys.stderr)
            sys.exit(1)
        files = [p for p in sorted(src.iterdir()) if p.suffix.lower() in CHASSIS_FW_SUFFIXES]
        if not files:
            print(f"✗ 目录下无 .bin/.hex: {src}", file=sys.stderr)
            sys.exit(1)
        for f in files:
            pack_one(f, args.base_url, args.target_model)
            print()
    elif args.firmware:
        pack_one(Path(args.firmware), args.base_url, args.target_model)
    else:
        ap.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
