# -*- coding: utf-8 -*-
"""
微博超话自动签到脚本（青龙面板版）

功能：
  1. 根据抓包得到的 cardlist 链接自动获取「关注的超话」列表
  2. 逐个超话签到
  3. 支持多账号（用 ';' 分隔多个链接）
  4. 支持签到结果推送（钉钉 / 企业微信 / Server酱 / Bark / PushPlus / Qmsg酱 / 飞书，可选）

依赖：
  pip install requests

环境变量（青龙面板 → 环境变量 → 新建，自动拆分选「否」）：

  核心（必需）：
  Ocn__Weibo_Card__List               手机端抓包得到的 cardlist 原始链接，
                                     需包含 aid / gsid / from / s 字段，
                                     多个账号用英文分号 ';' 分隔。
                                     （详见 README 抓包教程）

  签到节奏（可选）：
  Ocn__Weibo_Sign_Sleep__Min        签到之间随机等待的最小秒数，默认 5
  Ocn__Weibo_Sign_Sleep__Max        签到之间随机等待的最大秒数，默认 12
                                     建议保持默认，避免过快触发微博反作弊机制。

  推送通知（全部可选，不填则不推送）：
  Ocn__Weibo_Dingtalk__Webhook      钉钉群机器人 webhook 完整地址
  Ocn__Weibo_Dingtalk__Secret       钉钉机器人加签密钥（机器人选「加签」时必填）
  Ocn__Weibo_Wecom__Webhook         企业微信群机器人 webhook（完整 URL 或仅 key）
  Ocn__Weibo_Serverchan__Key        Server酱 SendKey（微信推送）
  Ocn__Weibo_Bark__Server           Bark 推送完整地址（含 device_key，iOS）
  Ocn__Weibo_Pushplus__Token        PushPlus 的 token（微信公众号推送）
  Ocn__Weibo_Qmsg__Key              Qmsg酱 Key（QQ 推送）
  Ocn__Weibo_Feishu__Webhook        飞书群机器人 webhook 完整地址

定时任务（青龙面板）：
  命令：task weibo_chaohua_sign.py
  定时规则示例：0 30 8 * * *   （每天 08:30 执行）

作者：WorkBuddy 为你定制
"""

import os
import re
import sys
import json
import time
import random
import hashlib
import hmac
import base64
import urllib.parse
import urllib.request

# 解决青龙面板下部分环境无默认编码导致日志乱码的问题
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def log(msg):
    """带时间戳的日志输出"""
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


# ---------------------------------------------------------------
# 通用请求
# ---------------------------------------------------------------
def http_get(url, headers=None, timeout=20):
    """发送 GET 请求并返回解析后的 JSON，失败抛出异常"""
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_post_json(url, payload, timeout=20):
    """发送 POST(JSON) 请求并返回解析后的 JSON"""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def extract_params(cardlist_url):
    """
    从抓包得到的 cardlist 原始链接中提取请求参数。
    微博超话列表接口形如：
      https://api.weibo.cn/2/cardlist?aid=xxx&gsid=xxx&from=xxx&s=xxx&...
    这里仅保留 4 个关键字段，避免携带多余参数。
    """
    parsed = urllib.parse.urlparse(cardlist_url)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

    required = ["aid", "gsid", "from", "s"]
    params = {}
    for key in required:
        values = query.get(key)
        if not values:
            raise ValueError(
                f"抓包链接缺少必需参数 `{key}`，请确认复制了完整的 cardlist 链接。"
            )
        params[key] = values[0]

    # 补固定字段（部分接口需要）
    params["c"] = "iphone"
    params["wm"] = "3333_2001"
    params["language"] = "zh_CN"
    params["skin"] = "default"
    params["v_p"] = "40"
    params["from"] = query.get("from", [values[0] if values else "10A9395010"])[0]

    return params


def get_topic_list(params):
    """
    获取关注的超话列表。
    返回 [(container_id, title), ...]
    """
    url = "https://api.weibo.cn/2/cardlist?" + urllib.parse.urlencode(params)
    headers = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 15_0 like Mac OS X) "
                      "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148",
    }
    data = http_get(url, headers=headers)

    topics = []
    cards = data.get("cards", [])
    for card in cards:
        card_group = card.get("card_group", [])
        for item in card_group:
            if item.get("card_type") in ("11", "8"):
                title = item.get("title_sub") or item.get("title") or ""
                container_id = None
                # 优先从 scheme 中解析，例如
                # sinaweibo://pageinfo?containerid=100808xxxx-super_index
                scheme = item.get("scheme", "")
                m = re.search(r"containerid=([0-9a-zA-Z_\-]+)", scheme)
                if m:
                    container_id = m.group(1)
                if title and container_id:
                    topics.append((container_id, title))
    return topics


def sign_topic(params, container_id, title):
    """
    对指定超话签到。
    返回 (成功标志, 结果文字)
    """
    sign_params = {
        "aid": params.get("aid", ""),
        "gsid": params.get("gsid", ""),
        "from": params.get("from", ""),
        "s": params.get("s", ""),
        "c": "iphone",
        "containerid": container_id,
        "luicode": "10000011",
        "lfid": "100103type%3D1%26q%3D%E8%B6%85%E8%AF%9D",
        "wm": "3333_2001",
        "language": "zh_CN",
        "skin": "default",
        "v_p": "40",
        "round": "0",
        "oriuicode": "10000011",
        "oriuri": "sinaweibo://pageinfo%3Fcontainerid%3D" + container_id,
    }
    url = "https://api.weibo.cn/2/page/button?" + urllib.parse.urlencode(sign_params)
    headers = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 15_0 like Mac OS X) "
                      "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148",
    }
    data = http_get(url, headers=headers)

    # 常见返回码
    code = str(data.get("code", ""))
    msg = data.get("msg", "")
    result = data.get("result", {})

    if code == "1" or code == "100000":
        # 签到成功
        if isinstance(result, dict) and "连续签到" in str(result.get("desc", "")):
            return True, f"{title}: {result.get('desc', '签到成功')}"
        return True, f"{title}: 签到成功"
    elif code == "100001":
        return False, f"{title}: 已签到过"
    elif code == "382004":
        return False, f"{title}: 签到失败（可能触发验证）"
    elif code == "-100":
        return False, f"{title}: 登录失效（gsid 过期，需重新抓包）"
    else:
        return False, f"{title}: 未知返回 code={code} msg={msg}"


# ---------------------------------------------------------------
# 推送通知
# ---------------------------------------------------------------
def push_dingtalk(webhook, secret, title, content):
    """钉钉群机器人推送（支持加签）"""
    url = webhook
    if secret:
        timestamp = str(round(time.time() * 1000))
        string_to_sign = f"{timestamp}\n{secret}"
        hmac_code = hmac.new(
            secret.encode("utf-8"),
            string_to_sign.encode("utf-8"),
            digestmod=hashlib.sha256,
        ).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}timestamp={timestamp}&sign={sign}"
    payload = {
        "msgtype": "text",
        "text": {"content": f"{title}\n{content}"},
    }
    resp = http_post_json(url, payload)
    if resp.get("errcode", 0) != 0:
        raise RuntimeError(f"钉钉返回错误: {resp}")


def push_wecom(webhook, title, content):
    """企业微信群机器人推送"""
    # 若只填了 key，自动补全域名
    if not webhook.startswith("http"):
        webhook = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=" + webhook
    payload = {
        "msgtype": "text",
        "text": {"content": f"{title}\n{content}"},
    }
    resp = http_post_json(webhook, payload)
    if resp.get("errcode", 0) != 0:
        raise RuntimeError(f"企业微信返回错误: {resp}")


def push_serverchan(key, title, content):
    """Server酱（方糖）微信推送"""
    # 兼容 sctp 开头的方糖专属通道
    if key.startswith("sctp"):
        uid, _, _ = key.partition("t")
        url = f"https://{uid}.push.ft07.com/send/{key}.send"
    else:
        url = f"https://sctapi.ftqq.com/{key}.send"
    data = urllib.parse.urlencode({"title": title, "desp": content}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    urllib.request.urlopen(req, timeout=20)


def push_bark(server, title, content):
    """Bark（iOS 推送），server 为完整的 Bark 推送地址（含 device_key）"""
    url = server.rstrip("/")
    data = urllib.parse.urlencode({"title": title, "body": content})
    req = urllib.request.Request(url + "/" + data, method="GET")
    urllib.request.urlopen(req, timeout=20)


def push_pushplus(token, title, content):
    """PushPlus（微信公众号推送）"""
    url = "https://www.pushplus.plus/send"
    data = urllib.parse.urlencode({"token": token, "title": title, "content": content, "template": "txt"}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def push_qmsg(key, title, content):
    """Qmsg酱（QQ 推送）"""
    url = f"https://qmsg.zendee.cn/send/{key}"
    data = urllib.parse.urlencode({"msg": f"{title}\n{content}"}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        result = json.loads(resp.read().decode("utf-8"))
        if not result.get("success", False):
            raise RuntimeError(f"Qmsg酱返回错误: {result}")


def push_feishu(webhook, title, content):
    """飞书群机器人推送"""
    payload = {
        "msg_type": "text",
        "content": {"text": f"{title}\n{content}"},
    }
    resp = http_post_json(webhook, payload)
    if resp.get("code", 0) not in (0,):
        raise RuntimeError(f"飞书返回错误: {resp}")


def push_notify(title, content):
    """按需推送，全部配置缺失则静默跳过"""
    title = title.replace("\n", " ")  # 标题压成单行，兼容各渠道

    dingtalk_webhook = os.getenv("Ocn__Weibo_Dingtalk__Webhook", "").strip()
    dingtalk_secret = os.getenv("Ocn__Weibo_Dingtalk__Secret", "").strip()
    wecom_webhook = os.getenv("Ocn__Weibo_Wecom__Webhook", "").strip()
    serverchan_key = os.getenv("Ocn__Weibo_Serverchan__Key", "").strip()
    bark_server = os.getenv("Ocn__Weibo_Bark__Server", "").strip()
    pushplus_token = os.getenv("Ocn__Weibo_Pushplus__Token", "").strip()
    qmsg_key = os.getenv("Ocn__Weibo_Qmsg__Key", "").strip()
    feishu_webhook = os.getenv("Ocn__Weibo_Feishu__Webhook", "").strip()

    ok_channels = []

    if dingtalk_webhook:
        try:
            push_dingtalk(dingtalk_webhook, dingtalk_secret, title, content)
            ok_channels.append("钉钉")
        except Exception as e:
            log(f"[推送] 钉钉 失败: {e}")

    if wecom_webhook:
        try:
            push_wecom(wecom_webhook, title, content)
            ok_channels.append("企业微信")
        except Exception as e:
            log(f"[推送] 企业微信 失败: {e}")

    if serverchan_key:
        try:
            push_serverchan(serverchan_key, title, content)
            ok_channels.append("Server酱")
        except Exception as e:
            log(f"[推送] Server酱 失败: {e}")

    if bark_server:
        try:
            push_bark(bark_server, title, content)
            ok_channels.append("Bark")
        except Exception as e:
            log(f"[推送] Bark 失败: {e}")

    if pushplus_token:
        try:
            push_pushplus(pushplus_token, title, content)
            ok_channels.append("PushPlus")
        except Exception as e:
            log(f"[推送] PushPlus 失败: {e}")

    if qmsg_key:
        try:
            push_qmsg(qmsg_key, title, content)
            ok_channels.append("Qmsg酱")
        except Exception as e:
            log(f"[推送] Qmsg酱 失败: {e}")

    if feishu_webhook:
        try:
            push_feishu(feishu_webhook, title, content)
            ok_channels.append("飞书")
        except Exception as e:
            log(f"[推送] 飞书 失败: {e}")

    if ok_channels:
        log(f"[推送] 已通过 {', '.join(ok_channels)} 发送通知")
    else:
        log("[推送] 未配置任何通知渠道，跳过推送")


# ---------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------
def main():
    cardlist_urls = os.getenv("Ocn__Weibo_Card__List", "").strip()
    if not cardlist_urls:
        log("错误：未配置环境变量 Ocn__Weibo_Card__List，请参考 README 抓包教程。")
        sys.exit(1)

    sleep_min = int(os.getenv("Ocn__Weibo_Sign_Sleep__Min", "5") or 5)
    sleep_max = int(os.getenv("Ocn__Weibo_Sign_Sleep__Max", "12") or 12)

    accounts = [u.strip() for u in cardlist_urls.split(";") if u.strip()]
    log(f"共检测到 {len(accounts)} 个账号")

    all_lines = []
    total_success = 0
    total_failed = 0

    for idx, raw_url in enumerate(accounts, 1):
        log(f"\n========== 开始处理账号 {idx}/{len(accounts)} ==========")
        try:
            params = extract_params(raw_url)
            topics = get_topic_list(params)
            log(f"获取到 {len(topics)} 个关注的超话")
        except Exception as e:
            log(f"账号 {idx} 获取超话列表失败：{e}")
            all_lines.append(f"账号{idx}: 获取超话列表失败({e})")
            total_failed += 1
            continue

        success = 0
        failed = 0
        for i, (container_id, title) in enumerate(topics, 1):
            try:
                ok, text = sign_topic(params, container_id, title)
            except Exception as e:
                ok, text = False, f"{title}: 请求异常 {e}"
            if ok:
                success += 1
                log(f"  ✅ [{i}/{len(topics)}] {text}")
            else:
                failed += 1
                log(f"  ❌ [{i}/{len(topics)}] {text}")
            all_lines.append(text)
            # 随机等待，避免触发反作弊
            if i < len(topics):
                time.sleep(random.randint(sleep_min, sleep_max))

        total_success += success
        total_failed += failed
        log(f"账号 {idx} 完成：成功 {success}，失败/已签 {failed}")

    # 汇总
    summary = (
        f"微博超话签到完成\n"
        f"账号数：{len(accounts)}\n"
        f"成功：{total_success}，失败/已签：{total_failed}\n"
    )
    log("\n" + summary)
    content = summary + "\n明细：\n" + "\n".join(all_lines)
    push_notify("微博超话签到报告", content)


if __name__ == "__main__":
    main()
