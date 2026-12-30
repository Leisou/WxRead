import json
import logging
import os
import random
import time

import requests

from config import (
    PUSHPLUS_FAIL_CHANNEL,
    PUSHPLUS_SUCCESS_CHANNEL,
    PUSHPLUS_TOKEN,
    PUSHPLUS_WEBHOOK_OPTION,
    SERVERCHAN_SPT,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    WXPUSHER_SPT,
)

logger = logging.getLogger(__name__)

# 失败通知已发出时写入该标记文件，供 GitHub Actions 兜底步骤去重。
FAILURE_MARK_FILE = ".pushplus_failure_notified"


class PushPlusError(Exception):
    """pushplus 接口返回了非 200 的业务码（HTTP 状态码仍是 200）。"""


def mark_failure_notified():
    """记录「失败通知已由脚本发出」，避免兜底步骤重复推送。"""
    try:
        with open(FAILURE_MARK_FILE, "w", encoding="utf-8") as fh:
            fh.write("1")
    except OSError as exc:
        logger.debug("写入失败标记文件失败：%s", exc)


class PushNotification:
    def __init__(self):
        self.pushplus_url = "https://www.pushplus.plus/send"
        self.telegram_url = "https://api.telegram.org/bot{}/sendMessage"
        self.server_chan_url = "https://sctapi.ftqq.com/{}.send"
        self.wxpusher_simple_url = "https://wxpusher.zjiecode.com/api/send/message/{}/{}"
        self.headers = {"Content-Type": "application/json"}
        self.proxies = {
            "http": os.getenv("http_proxy"),
            "https": os.getenv("https_proxy"),
        }

    def _pushplus_once(self, payload):
        """发送一次 pushplus 请求，并校验业务返回码。"""
        response = requests.post(
            self.pushplus_url,
            data=json.dumps(payload).encode("utf-8"),
            headers=self.headers,
            timeout=10,
        )
        response.raise_for_status()
        logger.info("PushPlus 响应: %s", response.text)

        try:
            result = response.json()
        except ValueError:
            # 极少数情况下返回非 JSON，按 HTTP 成功处理，避免误判。
            return True

        code = result.get("code")
        if code not in (None, 200):
            raise PushPlusError(f"code={code}, msg={result.get('msg')}")
        return True

    def _build_pushplus_payload(self, content, token, title, channel, option):
        payload = {"token": token, "title": title, "content": content}
        if channel:
            payload["channel"] = channel
        if option:
            payload["option"] = option
        return payload

    def _pushplus_with_retry(self, payload, attempts, sleep_range):
        for attempt in range(attempts):
            try:
                return self._pushplus_once(payload)
            except (requests.exceptions.RequestException, PushPlusError) as exc:
                logger.error("PushPlus 推送失败: %s", exc)
                if attempt < attempts - 1:
                    sleep_time = random.randint(*sleep_range)
                    logger.info("%d 秒后重试...", sleep_time)
                    time.sleep(sleep_time)
        return False

    def push_pushplus(self, content, token, is_success):
        """按结果分流推送。

        成功 -> 不传 channel，沿用 pushplus 个人中心的默认渠道（钉钉机器人）
        失败 -> PUSHPLUS_FAIL_CHANNEL（默认 wechat，即 pushplus 微信服务号）
        """
        title = f"微信阅读-{'成功' if is_success else '失败'}"

        if is_success:
            channel = PUSHPLUS_SUCCESS_CHANNEL
            option = PUSHPLUS_WEBHOOK_OPTION if channel == "webhook" else ""
            attempts, sleep_range = 5, (180, 360)
        else:
            channel = PUSHPLUS_FAIL_CHANNEL
            option = ""
            # 失败告警要尽快送达，缩短重试间隔。
            attempts, sleep_range = 3, (30, 60)

        if channel == "webhook" and not option:
            logger.warning(
                "成功渠道设为 webhook 但未配置 PUSHPLUS_WEBHOOK_OPTION，"
                "改为沿用 pushplus 默认渠道。"
            )
            channel = ""

        payload = self._build_pushplus_payload(content, token, title, channel, option)
        if self._pushplus_with_retry(payload, attempts, sleep_range):
            return True

        # 成功消息走钉钉失败时，降级到微信服务号，避免通知丢失。
        if is_success and channel != PUSHPLUS_FAIL_CHANNEL:
            logger.warning("钉钉渠道推送失败，降级到失败渠道（%s）重试。", PUSHPLUS_FAIL_CHANNEL)
            fallback_title = f"{title}（钉钉推送失败）"
            fallback = self._build_pushplus_payload(
                content, token, fallback_title, PUSHPLUS_FAIL_CHANNEL, ""
            )
            return self._pushplus_with_retry(fallback, 3, (30, 60))

        return False

    def push_telegram(self, content, bot_token, chat_id):
        url = self.telegram_url.format(bot_token)
        payload = {"chat_id": chat_id, "text": content}

        try:
            response = requests.post(url, json=payload, proxies=self.proxies, timeout=30)
            logger.info("Telegram 响应: %s", response.text)
            response.raise_for_status()
            return True
        except Exception as exc:
            logger.error("Telegram 代理发送失败: %s", exc)
            try:
                response = requests.post(url, json=payload, timeout=30)
                response.raise_for_status()
                return True
            except Exception as inner_exc:
                logger.error("Telegram 发送失败: %s", inner_exc)
                return False

    def push_wxpusher(self, content, spt):
        attempts = 5
        url = self.wxpusher_simple_url.format(spt, content)

        for attempt in range(attempts):
            try:
                response = requests.get(url, timeout=10)
                response.raise_for_status()
                logger.info("WxPusher 响应: %s", response.text)
                return True
            except requests.exceptions.RequestException as exc:
                logger.error("WxPusher 推送失败: %s", exc)
                if attempt < attempts - 1:
                    sleep_time = random.randint(180, 360)
                    logger.info("%d 秒后重试...", sleep_time)
                    time.sleep(sleep_time)
        return False

    def push_serverChan(self, content, spt, is_success):
        attempts = 5
        url = self.server_chan_url.format(spt)

        title = f"微信阅读-{'成功' if is_success else '失败'}"

        for attempt in range(attempts):
            try:
                response = requests.post(
                    url,
                    data=json.dumps({"title": title, "desp": content}).encode("utf-8"),
                    headers=self.headers,
                    timeout=10,
                )
                response.raise_for_status()
                logger.info("ServerChan 响应: %s", response.text)
                return True
            except requests.exceptions.RequestException as exc:
                logger.error("ServerChan 推送失败: %s", exc)
                if attempt < attempts - 1:
                    sleep_time = random.randint(180, 360)
                    logger.info("%d 秒后重试...", sleep_time)
                    time.sleep(sleep_time)
        return False


def push(content, method, is_success = True):
    notifier = PushNotification()

    if method in (None, ""):
        logger.warning("未配置推送渠道，跳过推送。")
        return False

    method = str(method).lower()

    if method == "pushplus":
        result = notifier.push_pushplus(content, PUSHPLUS_TOKEN, is_success)
        if not is_success and result:
            mark_failure_notified()
        return result
    if method == "telegram":
        return notifier.push_telegram(content, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)
    if method == "wxpusher":
        return notifier.push_wxpusher(content, WXPUSHER_SPT)
    if method == "serverchan":
        return notifier.push_serverChan(content, SERVERCHAN_SPT, is_success)

    logger.warning("无效的通知渠道 '%s'，已跳过推送。支持：pushplus、telegram、wxpusher、serverchan", method)
    return False
