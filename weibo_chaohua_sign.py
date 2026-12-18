# -*- coding: utf-8 -*-
"""
微博超话自动签到脚本（青龙面板版 · 微博官方 Android 版适配）

功能：
  1. 根据抓包得到的 flowlist 链接自动获取「已关注的超话」列表
  2. 逐个超话签到（只签已关注，跳过推荐）
  3. 支持多账号（用 ';' 分隔多个链接）
  4. 支持签到结果推送（钉钉 / 企业微信 / Server酱 / Bark / PushPlus / Qmsg酱 / 飞书，可选）

依赖：
  无第三方库，仅用 Python 标准库（urllib / json 等）

环境变量（青龙面板 → 环境变量 → 新建，自动拆分选「否」）：

  核心（必需）：
  Ocn__Weibo_Card__List               手机端（微博官方 Android 版）抓包得到的
                                     flowlist 原始链接，需包含 gsid / aid / from /
                                     s / uid 等字段，多个账号用英文分号 ';' 分隔。
                                     （详见 README 抓包教程）

  签到节奏（可选）：
  Ocn__Weibo_Sign_Sleep__Min        签到之间随机等待的最小秒数，默认 5
  Ocn__Weibo_Sign_Sleep__Max        签到之间随机等待的最大秒数，默认 12
                                     建议保持默认，避免过快触发微博反作弊机制。

  鉴权（可选，默认空）：
  Ocn__Weibo_Auth__Token            客户端签名头 Authorization 的 WB-SUT 值
                                    （形如 "_2A25..."）。留空时脚本仅用 gsid 请求，
                                    多数情况下可正常工作；如遇鉴权失败再填。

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
        raw = resp.read()
        # 微博接口可能返回 gzip/br 压缩，这里主动尝试解压
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
        if encoding == "gzip":
            import gzip
            raw = gzip.decompress(raw)
        elif encoding == "br":
            try:
                import brotli
                raw = brotli.decompress(raw)
            except ImportError:
                pass
        return json.loads(raw.decode("utf-8"))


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


# ---------------------------------------------------------------
# 参数提取
# ---------------------------------------------------------------
ANDROID_UA = "BPB00_15_weibo_16.12.2_android"


def extract_params(raw_url):
    """
    从抓包得到的 flowlist 原始链接中提取请求参数。
    微博超话列表接口（官方 Android 版）形如：
      https://api.weibo.cn/2/flowlist?aid=xxx&gsid=xxx&from=xxx&s=xxx&uid=xxx&...
    这里保留关键字段，其余固定字段按需补齐。
    """
    parsed = urllib.parse.urlparse(raw_url)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

    required = ["gsid", "aid", "from", "s"]
    params = {}
    for key in required:
        values = query.get(key)
        if not values:
            raise ValueError(
                f"抓包链接缺少必需参数 `{key}`，请确认复制了完整的 flowlist 链接。"
            )
        params[key] = values[0]

    # uid：超话列表请求里有，签到也会用到，尽量保留
    uid = query.get("uid")
    params["uid"] = uid[0] if uid else ""

    # 记录原始 UA（若抓包链接里带了 ua，可优先沿用，便于保持一致）
    ua = query.get("ua")
    params["_ua"] = ua[0] if ua else ANDROID_UA

    # 固定字段
    params["c"] = "android"
    params["wm"] = "44904_0001"
    params["lang"] = "zh_CN"
    params["skin"] = "default"
    params["v_p"] = "93"

    return params


def build_headers(params, auth_token=""):
    """构造请求头（尽量贴近官方 Android 版客户端）"""
    headers = {
        "User-Agent": params.get("_ua", ANDROID_UA),
        "X-Log-Uid": params.get("uid", ""),
    }
    if auth_token:
        headers["Authorization"] = f"WB-SUT {auth_token}"
    return headers


# ---------------------------------------------------------------
# 获取超话列表
# ---------------------------------------------------------------
def get_topic_list(params, auth_token=""):
    """
    获取「已关注」的超话列表（官方 Android 版 flowlist 接口）。
    返回 [(container_id, title), ...]
    """
    url_params = {
        "aid": params["aid"],
        "gsid": params["gsid"],
        "from": params["from"],
        "s": params["s"],
        "c": "android",
        "uid": params.get("uid", ""),
        "flowId": "231093_-_chaohua",
        "containerid": "231093_-_chaohua",
        "transType": "cardlist",
        "count": "20",
        "pageDataType": "flow",
        "request_source_type": "flow",
        "is_container": "1",
        "trim_level": "1",
        "wm": "44904_0001",
        "lang": "zh_CN",
        "skin": "default",
        "v_p": "93",
    }
    url = "https://api.weibo.cn/2/flowlist?" + urllib.parse.urlencode(url_params)
    headers = build_headers(params, auth_token)
    data = http_get(url, headers=headers)

    topics = []
    seen = set()

    def walk(node):
        """递归遍历 items 树，收集「已关注」的超话卡片（card_type==8 且 followed==1）。

        注意：flowlist 会同时返回「已关注」和「推荐关注」两类超话卡片，
        推荐卡片 followed==0（且 buttons 里有 type=follow 的关注按钮），
        必须用 followed==1 过滤，否则会误签未关注的超话（等于变相关注）。
        """
        if isinstance(node, dict):
            if str(node.get("card_type")) == "8":
                # 只处理已关注的超话，跳过推荐（followed != 1）
                if node.get("followed") == 1:
                    title = node.get("title_sub") or node.get("title") or ""
                    m = re.search(r"containerid=([0-9a-zA-Z_\-]+)",
                                  node.get("scheme", "") or "")
                    container_id = m.group(1) if m else None
                    if title and container_id and container_id not in seen:
                        seen.add(container_id)
                        topics.append((container_id, title))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data.get("items", []))
    return topics


# ---------------------------------------------------------------
# 签到
# ---------------------------------------------------------------
def sign_topic(params, container_id, title, auth_token=""):
    """
    对指定超话签到（官方 Android 版：2/page/button 转发到 active_checkin）。
    返回 (成功标志, 结果文字)
    """
    # 内层真实签到接口参数
    inner_params = {
        "in_page": "1",
        "lfid": "231093_-_chaohua",
        "moment": "",
        "moment_date": "",
        "pageid": container_id,
        "scene_id": "page_header_checkin",
        "sg_tab_config": "2",
        "sg_widget_state": "1",
    }
    inner_url = "http://i.chaohua.weibo.com/mobile/shproxy/active_checkin?" + urllib.parse.urlencode(inner_params)

    sign_params = {
        "request_url": inner_url,
        "aid": params["aid"],
        "gsid": params["gsid"],
        "from": params["from"],
        "s": params["s"],
        "c": "android",
        "lfid": "231093_-_chaohua",
        "fid": container_id + "_-_recommend",
        "wm": "44904_0001",
        "lang": "zh_CN",
        "skin": "default",
        "v_p": "93",
    }
    url = "https://api.weibo.cn/2/page/button?" + urllib.parse.urlencode(sign_params)
    headers = build_headers(params, auth_token)
    data = http_get(url, headers=headers)

    result = data.get("result", None)
    msg = data.get("msg", "")
    button = data.get("button", {})
    ext_button = data.get("ext_button", {})
    button_name = button.get("name", "")
    ext_name = ext_button.get("name", "")

    # 已签到过：msg 含「已签」等，属正常状态，不算失败
    if "已签" in str(msg) or ext_name == "已签" or button_name == "已签":
        return False, f"{title}: 已签到过"
    # 签到成功：result == 1，且 button.name 形如「连签N天」
    if result == 1:
        if button_name.startswith("连签"):
            return True, f"{title}: 签到成功（{button_name}）"
        return True, f"{title}: 签到成功"
    # 登录失效
    if result == -100 or (isinstance(result, int) and result < 0):
        return False, f"{title}: 登录失效（gsid 过期，需重新抓包）"
    # 其他
    return False, f"{title}: 签到失败 result={result} msg={msg}"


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
    title = title.replace("\n", " ")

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
    raw_urls = os.getenv("Ocn__Weibo_Card__List", "").strip()
    if not raw_urls:
        log("错误：未配置环境变量 Ocn__Weibo_Card__List，请参考 README 抓包教程。")
        sys.exit(1)

    auth_token = os.getenv("Ocn__Weibo_Auth__Token", "").strip()

    sleep_min = int(os.getenv("Ocn__Weibo_Sign_Sleep__Min", "5") or 5)
    sleep_max = int(os.getenv("Ocn__Weibo_Sign_Sleep__Max", "12") or 12)

    accounts = [u.strip() for u in raw_urls.split(";") if u.strip()]
    log(f"共检测到 {len(accounts)} 个账号")

    all_lines = []
    total_success = 0
    total_failed = 0
    total_already = 0

    for idx, raw_url in enumerate(accounts, 1):
        log(f"\n========== 开始处理账号 {idx}/{len(accounts)} ==========")
        try:
            params = extract_params(raw_url)
            topics = get_topic_list(params, auth_token)
            log(f"获取到 {len(topics)} 个关注的超话")
        except Exception as e:
            log(f"账号 {idx} 获取超话列表失败：{e}")
            all_lines.append(f"账号{idx}: 获取超话列表失败({e})")
            total_failed += 1
            continue

        success = 0
        failed = 0
        already = 0
        for i, (container_id, title) in enumerate(topics, 1):
            try:
                ok, text = sign_topic(params, container_id, title, auth_token)
            except Exception as e:
                ok, text = False, f"{title}: 请求异常 {e}"
            if ok:
                success += 1
                log(f"  ✅ [{i}/{len(topics)}] {text}")
            elif "已签到过" in text:
                already += 1
                log(f"  ⏭ [{i}/{len(topics)}] {text}")
            else:
                failed += 1
                log(f"  ❌ [{i}/{len(topics)}] {text}")
            all_lines.append(text)
            if i < len(topics):
                time.sleep(random.randint(sleep_min, sleep_max))

        total_success += success
        total_failed += failed
        total_already += already
        log(f"账号 {idx} 完成：成功 {success}，已签过 {already}，失败 {failed}")

    summary = (
        f"微博超话签到完成\n"
        f"账号数：{len(accounts)}\n"
        f"成功：{total_success}，已签过：{total_already}，失败：{total_failed}\n"
    )
    log("\n" + summary)
    content = summary + "\n明细：\n" + "\n".join(all_lines)
    push_notify("微博超话签到报告", content)


if __name__ == "__main__":
    main()
