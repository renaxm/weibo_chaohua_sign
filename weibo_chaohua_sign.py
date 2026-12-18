# -*- coding: utf-8 -*-
"""
微博超话自动签到脚本（青龙面板版 · 微博官方 Android 版适配）

功能：
  1. 根据抓包得到的 flowlist 链接自动获取「我关注的全部超话」列表
  2. 逐个超话签到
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
from collections import Counter
from dataclasses import dataclass, field

# 解决青龙面板下部分环境无默认编码导致日志乱码的问题
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def log(msg):
    """带时间戳的日志输出"""
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


# ---------------------------------------------------------------
# 常量
# ---------------------------------------------------------------
ANDROID_UA = "BPB00_15_weibo_16.12.2_android"

# 各请求通用的固定参数（提取自官方 Android 版抓包）
COMMON_PARAMS = {
    "c": "android",
    "wm": "44904_0001",
    "lang": "zh_CN",
    "skin": "default",
    "v_p": "93",
}

# 「我的超话-关注」专属流：该列表只含已关注超话，不会混入推荐。
# 不能用超话社区首页的 flowId=231093_-_chaohua——它返回的是
# 「最近访问 + 推荐」混合流，followed 字段不可靠，会漏签/误签。
FOLLOWED_FLOW_ID = "232478_-_super_topic_followed"
FOLLOWED_LFID = "232478_-_mine_topic"

LIST_MAX_PAGES = 10  # 关注列表最多翻页数（防止异常死循环）

# 签到结果状态
ST_SUCCESS = "success"      # 本次新签成功
ST_ALREADY = "already"      # 今日已签过
ST_FAILED = "failed"        # 失败

# 报告版式
SEP_LINE = "━" * 22
ICON = {ST_SUCCESS: "✅", ST_ALREADY: "📌", ST_FAILED: "❌"}

# 环境变量名
ENV_CARD_LIST = "Ocn__Weibo_Card__List"
ENV_AUTH_TOKEN = "Ocn__Weibo_Auth__Token"
ENV_SLEEP_MIN = "Ocn__Weibo_Sign_Sleep__Min"
ENV_SLEEP_MAX = "Ocn__Weibo_Sign_Sleep__Max"


# ---------------------------------------------------------------
# 数据类
# ---------------------------------------------------------------
@dataclass
class AccountResult:
    """单账号签到结果（用于生成推送报告）"""
    name: str = ""
    label: str = ""
    ok: bool = False
    total: int = 0
    success: int = 0
    already: int = 0
    skipped: int = 0
    failed: int = 0
    max_days: int = 0
    lines: list = field(default_factory=list)


# ---------------------------------------------------------------
# 通用请求
# ---------------------------------------------------------------
def _decode_body(resp, raw):
    """按 Content-Encoding 解压响应体"""
    encoding = (resp.headers.get("Content-Encoding") or "").lower()
    if encoding == "gzip":
        import gzip
        return gzip.decompress(raw)
    if encoding == "br":
        try:
            import brotli
        except ImportError:
            raise RuntimeError("响应为 br 压缩但环境缺少 brotli 库，请 pip install brotli")
        return brotli.decompress(raw)
    return raw


def http_get(url, headers=None, timeout=20):
    """发送 GET 请求并返回解析后的 JSON，失败抛出异常"""
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = _decode_body(resp, resp.read())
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


def http_post_form(url, payload, timeout=20):
    """发送 POST(form) 请求并返回解析后的 JSON（无法解析时返回空 dict）"""
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = _decode_body(resp, resp.read())
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return {}


# ---------------------------------------------------------------
# 参数提取与请求头
# ---------------------------------------------------------------
def extract_params(raw_url):
    """
    从抓包得到的 flowlist 原始链接中提取鉴权参数。
    微博官方 Android 版接口形如：
      https://api.weibo.cn/2/flowlist?aid=xxx&gsid=xxx&from=xxx&s=xxx&uid=xxx&...
    这里只提取鉴权必需的字段，其余固定参数由 COMMON_PARAMS 提供。
    """
    parsed = urllib.parse.urlparse(raw_url)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

    params = {}
    for key in ("gsid", "aid", "from", "s"):
        values = query.get(key)
        if not values or not values[0]:
            raise ValueError(
                f"抓包链接缺少必需参数 `{key}`，请确认复制了完整的 flowlist 链接。"
            )
        params[key] = values[0]

    # uid：列表与签到请求都会用到
    uid = query.get("uid")
    params["uid"] = uid[0] if uid else ""

    return params


def build_headers(params, auth_token=""):
    """构造请求头（贴近官方 Android 版客户端）"""
    headers = {
        "User-Agent": ANDROID_UA,
        "X-Log-Uid": params.get("uid", ""),
    }
    if auth_token:
        headers["Authorization"] = f"WB-SUT {auth_token}"
    return headers


# ---------------------------------------------------------------
# 获取超话列表
# ---------------------------------------------------------------
def _collect_topic_cards(node, topics, seen):
    """递归遍历 items 树，收集超话卡片（card_type==8）。

    super_topic_followed 列表里所有 card_type==8 的卡片都是已关注超话，
    无需再按 followed 过滤。
    """
    if isinstance(node, dict):
        if str(node.get("card_type")) == "8":
            d = node.get("data") if isinstance(node.get("data"), dict) else node
            title = d.get("title_sub") or d.get("title") or ""
            m = re.search(r"containerid=([0-9a-zA-Z_\-]+)", d.get("scheme", "") or "")
            container_id = m.group(1) if m else None
            if title and container_id and container_id not in seen:
                seen.add(container_id)
                topics.append((container_id, title))
        for v in node.values():
            _collect_topic_cards(v, topics, seen)
    elif isinstance(node, list):
        for v in node:
            _collect_topic_cards(v, topics, seen)


def get_topic_list(params, auth_token=""):
    """
    获取「我关注的全部超话」列表（官方 Android 版 flowlist 接口）。
    自动翻页，直到某一页没有新超话（或达到页数上限）。

    返回 [(container_id, title), ...]
    """
    headers = build_headers(params, auth_token)
    topics = []
    seen = set()

    for page in range(1, LIST_MAX_PAGES + 1):
        url_params = {
            "aid": params["aid"],
            "gsid": params["gsid"],
            "from": params["from"],
            "s": params["s"],
            "uid": params.get("uid", ""),
            "flowId": FOLLOWED_FLOW_ID,
            "containerid": FOLLOWED_FLOW_ID,
            "fid": FOLLOWED_FLOW_ID,
            "lfid": FOLLOWED_LFID,
            "transType": "cardlist",
            "count": "50",
            "pageDataType": "feedStream",
            "request_source_type": "flow",
            "is_container": "1",
            "trim_level": "1",
            "pagingType": "page",
            "page": str(page),
            **COMMON_PARAMS,
        }
        url = "https://api.weibo.cn/2/flowlist?" + urllib.parse.urlencode(url_params)
        data = http_get(url, headers=headers)

        before = len(topics)
        _collect_topic_cards(data.get("items", []), topics, seen)
        if len(topics) == before:
            # 本页没有新超话，说明已取完
            break

    return topics


# ---------------------------------------------------------------
# 签到
# ---------------------------------------------------------------
def parse_sign_result(data, title):
    """
    解析签到接口响应，返回 (状态, 明细文字, 连签天数)。

    实测的两种响应（切勿用 ext_button.name 判断，新签成功时它同样是「已签」）：

    「本次新签成功」：
      {"result": 1, "msg": "", "button": {"name": "连签1天"},
       "ext_button": {"name": "已签"}, "scheme": "...check_int=1..."}

    「今天已签到」：
      {"errno": 382004, "errcode": 382004, "msg": "今天已签到", "ignore_code": 1}
      —— 没有 result 字段
    """
    result = data.get("result")
    msg = str(data.get("msg", ""))
    button_name = (data.get("button") or {}).get("name", "")

    # 今日已签：errcode / errno == 382004，msg 为「今天已签到」
    if data.get("errcode") == 382004 or data.get("errno") == 382004 or "已签到" in msg:
        return ST_ALREADY, f"{title} —— 今日已签", 0
    # 本次新签成功：result == 1，button.name 形如「连签N天」
    if result == 1:
        m = re.search(r"连签(\d+)天", button_name or "")
        if m:
            days = int(m.group(1))
            return ST_SUCCESS, f"{title} —— 签到成功（连签{days}天）", days
        return ST_SUCCESS, f"{title} —— 签到成功", 0
    # 登录失效（result 为负数）
    if isinstance(result, int) and result < 0:
        return ST_FAILED, f"{title} —— 登录失效（gsid 过期，需重新抓包）", 0
    return ST_FAILED, f"{title} —— 签到失败 result={result} msg={msg}", 0


def sign_topic(params, container_id, title, auth_token=""):
    """
    对指定超话签到（官方 Android 版：2/page/button 转发到 active_checkin）。
    返回 (状态, 明细文字, 连签天数)。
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
        "lfid": "231093_-_chaohua",
        "fid": container_id + "_-_recommend",
        **COMMON_PARAMS,
    }
    url = "https://api.weibo.cn/2/page/button?" + urllib.parse.urlencode(sign_params)
    data = http_get(url, headers=build_headers(params, auth_token))
    return parse_sign_result(data, title)


# ---------------------------------------------------------------
# 报告生成（贴吧签到同款 md 版式）
# ---------------------------------------------------------------
_MD_SPECIAL = set("\\`*_{}[]()#+-.!|:/<>")


def _md(s):
    """转义 Markdown 特殊字符（下划线、斜杠、方括号、冒号等）"""
    return "".join("\\" + ch if ch in _MD_SPECIAL else ch for ch in str(s))


def build_report(accounts):
    """
    生成推送报告。

    accounts: [ AccountResult, ... ]

    返回 (通知标题, md 正文, 纯文本正文)
    """
    ok_count = sum(1 for a in accounts if a.ok)
    total_accounts = len(accounts)
    mark = "✅" if ok_count == total_accounts else "⚠️"
    heading = f"{mark} 微博超话签到完成 · {ok_count}/{total_accounts} 账号正常"

    lines = [SEP_LINE]
    for a in accounts:
        lines.append(f"👤 {a.name} （{a.label}）")
        lines.append(
            f"🔔关注 {a.total} ｜ ✅ 新签 {a.success} ｜ 📌 已签 {a.already}"
            f" ｜ ⏭️ 跳过 {a.skipped} ｜ ❌ 失败 {a.failed}"
        )
        lines.append(f"🎖️ 最长连签 {str(a.max_days) + '天' if a.max_days else '—'}")
        if not a.lines:
            lines.append("⏭️ 无超话可签")
        for i, (status, text) in enumerate(a.lines, 1):
            lines.append(f"{ICON.get(status, '❌')} [{i}/{a.total}] {text}")
    lines.append(SEP_LINE)

    t = Counter()
    for a in accounts:
        t.update({
            "success": a.success, "already": a.already,
            "skipped": a.skipped, "failed": a.failed, "total": a.total,
        })
    lines.append(
        f"📊 合计：关注 {t['total']} · 新签 {t['success']} · 已签 {t['already']}"
        f" · 跳过 {t['skipped']} · 失败 {t['failed']}"
    )
    lines.append(f"🕐 {time.strftime('%Y-%m-%d %H:%M:%S')}")

    plain = "\n".join(lines)
    # md 版正文首行带 ### 标题，与贴吧签到同款样式；通知标题单独由 push 渠道传入
    md = "### " + _md(heading) + "\n" + "\n".join(_md(l) for l in lines)
    return heading, md, plain


# ---------------------------------------------------------------
# 推送通知
# ---------------------------------------------------------------
def push_dingtalk(webhook, title, content, secret=""):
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
    resp = http_post_json(url, {
        "msgtype": "text",
        "text": {"content": f"{title}\n{content}"},
    })
    if resp.get("errcode", 0) != 0:
        raise RuntimeError(f"钉钉返回错误: {resp}")


def push_wecom(webhook, title, content):
    """企业微信群机器人推送"""
    if not webhook.startswith("http"):
        webhook = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=" + webhook
    resp = http_post_json(webhook, {
        "msgtype": "text",
        "text": {"content": f"{title}\n{content}"},
    })
    if resp.get("errcode", 0) != 0:
        raise RuntimeError(f"企业微信返回错误: {resp}")


def push_serverchan(key, title, content):
    """Server酱（方糖）微信推送，兼容普通 SendKey 与 sctp 开头的新版 Key。
    desp 支持 Markdown，故传入 md 版正文。"""
    m = re.match(r"^sctp(\d+)t", key)
    if m:
        url = f"https://{m.group(1)}.push.ft07.com/send/{key}.send"
    else:
        url = f"https://sctapi.ftqq.com/{key}.send"
    http_post_form(url, {"title": title, "desp": content})


def push_bark(server, title, content):
    """Bark（iOS 推送），server 为完整的 Bark 推送地址（含 device_key）"""
    base = server.rstrip("/")
    url = f"{base}/{urllib.parse.quote(title)}/{urllib.parse.quote(content)}"
    http_get(url)


def push_pushplus(token, title, content):
    """PushPlus（微信公众号推送），markdown 模板渲染报告"""
    resp = http_post_form("https://www.pushplus.plus/send", {
        "token": token, "title": title, "content": content, "template": "markdown",
    })
    # PushPlus 成功时 code=200
    if resp and resp.get("code", 200) != 200:
        raise RuntimeError(f"PushPlus 返回错误: {resp}")


def push_qmsg(key, title, content):
    """Qmsg酱（QQ 推送）"""
    resp = http_post_form(f"https://qmsg.zendee.cn/send/{key}", {
        "msg": f"{title}\n{content}",
    })
    if resp and not resp.get("success", False):
        raise RuntimeError(f"Qmsg酱返回错误: {resp}")


def push_feishu(webhook, title, content):
    """飞书群机器人推送"""
    resp = http_post_json(webhook, {
        "msg_type": "text",
        "content": {"text": f"{title}\n{content}"},
    })
    if resp.get("code", 0) != 0:
        raise RuntimeError(f"飞书返回错误: {resp}")


# 推送渠道注册表：(显示名, 主参数环境变量, 推送函数, 额外环境变量参数, 正文格式 md/text)
_PUSH_CHANNELS = [
    ("钉钉", "Ocn__Weibo_Dingtalk__Webhook", push_dingtalk, ("Ocn__Weibo_Dingtalk__Secret",), "text"),
    ("企业微信", "Ocn__Weibo_Wecom__Webhook", push_wecom, (), "text"),
    ("Server酱", "Ocn__Weibo_Serverchan__Key", push_serverchan, (), "md"),
    ("Bark", "Ocn__Weibo_Bark__Server", push_bark, (), "text"),
    ("PushPlus", "Ocn__Weibo_Pushplus__Token", push_pushplus, (), "md"),
    ("Qmsg酱", "Ocn__Weibo_Qmsg__Key", push_qmsg, (), "text"),
    ("飞书", "Ocn__Weibo_Feishu__Webhook", push_feishu, (), "text"),
]


def push_notify(title, md_content, plain_content):
    """按配置逐个渠道推送；md 渠道发 md 版，纯文本渠道发纯文本版"""
    ok_channels = []

    for name, env_key, func, extra_env_keys, fmt in _PUSH_CHANNELS:
        main_value = os.getenv(env_key, "").strip()
        if not main_value:
            continue
        extra_values = [os.getenv(k, "").strip() for k in extra_env_keys]
        body = md_content if fmt == "md" else plain_content
        try:
            func(main_value, title, body, *extra_values)
            ok_channels.append(name)
        except Exception as e:
            log(f"[推送] {name} 失败: {e}")

    if ok_channels:
        log(f"[推送] 已通过 {', '.join(ok_channels)} 发送通知")
    else:
        log("[推送] 未配置任何通知渠道，跳过推送")


# ---------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------
def _safe_int(value, default):
    """安全解析整数，非法值回退默认值"""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _rand_sleep(sleep_min, sleep_max, reason=""):
    """随机等待，reason 用于日志提示"""
    seconds = random.randint(sleep_min, sleep_max)
    if seconds > 0:
        log(f"  💤 等待 {seconds} 秒{reason}")
        time.sleep(seconds)


def process_account(idx, raw_url, auth_token, sleep_min, sleep_max):
    """处理单个账号：获取列表 + 逐个签到，返回 AccountResult"""
    try:
        params = extract_params(raw_url)
        topics = get_topic_list(params, auth_token)
        log(f"获取到 {len(topics)} 个关注的超话")
    except Exception as e:
        log(f"账号 {idx} 获取超话列表失败：{e}")
        return AccountResult(
            name=f"账号{idx}", label=ENV_CARD_LIST, ok=False, failed=1,
            lines=[(ST_FAILED, f"获取超话列表失败（{e}）")],
        )

    label = f"uid: {params['uid']}" if params.get("uid") else ENV_CARD_LIST
    counts = {ST_SUCCESS: 0, ST_ALREADY: 0, ST_FAILED: 0}
    lines = []
    max_days = 0

    for i, (container_id, title) in enumerate(topics, 1):
        try:
            status, text, days = sign_topic(params, container_id, title, auth_token)
        except Exception as e:
            status, text, days = ST_FAILED, f"{title} —— 请求异常 {e}", 0
        counts[status] += 1
        max_days = max(max_days, days)
        lines.append((status, text))
        log(f"  {ICON[status]} [{i}/{len(topics)}] {text}")
        if i < len(topics):
            _rand_sleep(sleep_min, sleep_max)

    log(f"账号 {idx} 完成：新签 {counts[ST_SUCCESS]}，已签 {counts[ST_ALREADY]}，失败 {counts[ST_FAILED]}")
    return AccountResult(
        name=f"账号{idx}", label=label,
        ok=counts[ST_FAILED] == 0,
        total=len(topics),
        success=counts[ST_SUCCESS], already=counts[ST_ALREADY],
        failed=counts[ST_FAILED],
        max_days=max_days, lines=lines,
    )


def main():
    raw_urls = os.getenv(ENV_CARD_LIST, "").strip()
    if not raw_urls:
        log(f"错误：未配置环境变量 {ENV_CARD_LIST}，请参考 README 抓包教程。")
        sys.exit(1)

    auth_token = os.getenv(ENV_AUTH_TOKEN, "").strip()

    sleep_min = _safe_int(os.getenv(ENV_SLEEP_MIN), 5)
    sleep_max = _safe_int(os.getenv(ENV_SLEEP_MAX), 12)
    if sleep_min > sleep_max:
        sleep_min, sleep_max = sleep_max, sleep_min

    accounts = [u.strip() for u in raw_urls.split(";") if u.strip()]
    log(f"共检测到 {len(accounts)} 个账号")

    reports = []

    for idx, raw_url in enumerate(accounts, 1):
        log(f"\n========== 开始处理账号 {idx}/{len(accounts)} ==========")
        reports.append(process_account(idx, raw_url, auth_token, sleep_min, sleep_max))

        # 多账号之间也间隔一下，降低风控概率
        if idx < len(accounts):
            _rand_sleep(sleep_min, sleep_max, "（账号间隔）")

    heading, md_body, plain_body = build_report(reports)
    log("\n" + heading + "\n" + plain_body)
    push_notify(heading, md_body, plain_body)


if __name__ == "__main__":
    main()
