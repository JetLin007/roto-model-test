"""统一日志：优先使用 loguru（彩色/结构化），未安装则回退标准库 logging.

这样核心运行时仅依赖 paho-mqtt，不强制安装 loguru。
"""

from __future__ import annotations

import logging
import sys

try:
    from loguru import logger as _loguru_logger  # type: ignore

    _loguru_logger.remove()
    _loguru_logger.add(
        sys.stderr,
        format=(
            "<green>{time:HH:mm:ss.SSS}</green> | "
            "<level>{level:<7}</level> | "
            "<cyan>{name}</cyan>:<cyan>{line}</cyan> - "
            "<level>{message}</level>"
        ),
        level="DEBUG",
        backtrace=False,
        diagnose=False,
    )
    logger = _loguru_logger
    _HAS_LOGURU = True
except ImportError:  # 无 loguru 时回退到标准库 logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s - %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("cloud_sim")
    _HAS_LOGURU = False
    # 兼容 loguru 风格的 logger.success(...)，标准库无此方法，映射到 INFO
    if not hasattr(logger, "success"):
        logger.success = logger.info  # type: ignore[attr-defined]


def get_logger(name: str = "cloud_sim"):
    """返回当前统一 logger 实例."""
    if _HAS_LOGURU:
        return logger
    return logging.getLogger(name)


__all__ = ["logger", "get_logger"]
