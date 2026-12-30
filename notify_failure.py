# notify_failure.py 兜底失败通知：脚本异常退出时由 GitHub Actions 调用
"""当 main.py 因未预期异常退出、且脚本内部尚未发出失败通知时，
通过 pushplus 的失败渠道（默认微信服务号）补发一条告警。
"""
import logging
import os
import sys

from config import PUSH_METHOD
from push import FAILURE_MARK_FILE, push

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


def main():
    if not PUSH_METHOD:
        logger.info("未配置推送渠道，跳过兜底通知。")
        return 0

    if os.path.exists(FAILURE_MARK_FILE):
        logger.info("脚本内部已发出失败通知，跳过兜底通知。")
        return 0

    reason = os.getenv("WXREAD_FAILURE_REASON") or "阅读脚本异常退出，请查看 Actions 日志。"
    logger.warning("发送兜底失败通知：%s", reason)
    push(f"微信读书自动阅读失败。\n原因：{reason}", PUSH_METHOD, is_success=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
