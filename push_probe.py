# push_probe.py 推送链路验证脚本：只发报文，不执行阅读
"""用于手动验证 pushplus 分流是否生效。

用法：
    python push_probe.py success   # 发送成功报文，应走默认渠道（钉钉机器人）
    python push_probe.py failure   # 发送失败报文，应走微信服务号

脚本会把实际发出的请求体打印到日志，便于核对 channel 字段。
"""
import json
import logging
import os
import sys

import requests

from config import (
    PUSHPLUS_FAIL_CHANNEL,
    PUSHPLUS_SUCCESS_CHANNEL,
    PUSHPLUS_TOKEN,
    PUSHPLUS_WEBHOOK_OPTION,
)
from push import push

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

PUSHPLUS_URL = "https://www.pushplus.plus/send"


def describe(is_success):
    """打印本次将要使用的渠道，便于和 pushplus 后台核对。"""
    if is_success:
        channel = PUSHPLUS_SUCCESS_CHANNEL
        option = PUSHPLUS_WEBHOOK_OPTION if channel == "webhook" else ""
    else:
        channel = PUSHPLUS_FAIL_CHANNEL
        option = ""

    logger.info(
        "本次推送渠道: channel=%s, option=%s（留空表示沿用 pushplus 默认渠道）",
        channel or "<不传，走默认渠道>",
        option or "<无>",
    )


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("success", "failure"):
        logger.error("用法：python push_probe.py [success|failure]")
        return 2

    if not PUSHPLUS_TOKEN:
        logger.error("未配置 PUSHPLUS_TOKEN，无法验证。")
        return 2

    is_success = mode == "success"
    content = (
        "【验证】这是一条手动触发的成功报文，用于确认默认渠道（钉钉机器人）是否生效。"
        if is_success
        else "【验证】这是一条手动触发的失败报文，用于确认微信服务号渠道是否生效。"
    )

    describe(is_success)

    # 拦截一次请求，把实际请求体打印出来后再放行。
    original_post = requests.post
    logged = {"done": False}

    def traced_post(url, *args, **kwargs):
        if url == PUSHPLUS_URL and not logged["done"]:
            logged["done"] = True
            body = kwargs.get("data")
            if body is None and args:
                body = args[0]
            if isinstance(body, bytes):
                body = body.decode("utf-8", errors="replace")
            logger.info("实际请求体: %s", body)
        return original_post(url, *args, **kwargs)

    requests.post = traced_post
    try:
        result = push(content, "pushplus", is_success=is_success)
    finally:
        requests.post = original_post

    logger.info("推送结果: %s", "成功" if result else "失败")
    return 0 if result else 1


if __name__ == "__main__":
    sys.exit(main())
