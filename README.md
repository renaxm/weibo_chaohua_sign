# 微博超话签到脚本

> 一个从零定制的微博超话自动签到脚本，专为青龙面板设计，无需第三方仓库即可使用。

| 部署方式 | 运行环境 | 依赖 | 账号 | 通知渠道 |
| --- | --- | --- | --- | --- |
| 青龙面板订阅 | Python 3 | 零第三方库 | 多账号串行 | 7 种 webhook |

## 📑 目录

- [一键订阅（推荐）](#subscribe)
- [功能](#features)
- [准备：抓包获取 flowlist 链接](#prepare)
- [青龙面板部署](#deploy)
- [推送通知（可选）](#notify)
- [常见问题](#faq)
- [免责声明](#disclaimer)

---

<a id="subscribe"></a>

## 🚀 一键订阅（推荐）

青龙面板 → 「订阅管理」→ 「新建订阅」→ 粘贴：

```bash
ql repo https://github.com/renaxm/weibo_chaohua_sign.git "" "README.md" "" "main"
```

- 订阅后点「运行」，青龙会自动拉取 `weibo_chaohua_sign.py`
- 脚本头部声明的环境变量（`Ocn__Weibo_*`）会被青龙自动识别，你只需在「环境变量」里**填值**
- 再新建定时任务：命令 `task weibo_chaohua_sign.py`，定时规则 `0 30 8 * * *`

> [!NOTE]
> 手动部署方式见下方「青龙面板部署」。

<a id="features"></a>

## ✨ 功能

- ✅ 自动获取「我关注的全部超话」列表（走 `232478_-_super_topic_followed` 专属接口，只含已关注，绝不混入推荐超话）
- ✅ 关注列表自动翻页（最多 10 页），正常关注量下不漏签
- ✅ 逐个超话自动签到
- ✅ 多账号支持（分号分隔），账号间也随机间隔
- ✅ 随机等待，降低触发反作弊的风险
- ✅ 签到结果推送（钉钉 / 企业微信 / Server酱 / Bark / PushPlus / Qmsg酱 / 飞书，可选）
- ✅ 贴吧签到同款 Markdown 报告（标题 / 分隔线 / 账号统计 / 逐条明细 / 合计 / 时间）
- ✅ 严格区分「新签」与「今日已签」，不再混淆
- ✅ 零第三方库，仅依赖 Python 标准库

<a id="prepare"></a>

## 🔑 准备：抓包获取 flowlist 链接

这是脚本唯一的「钥匙」。需要一部 Android 手机（或模拟器）+ 抓包工具，使用**微博官方 Android 版** App。

**工具**

- 微博官方 Android 版 App（脚本按 16.x 版本接口适配）
- 抓包工具（推荐 ProxyPin，也可用 HttpCanary 等）

**步骤**

1. 打开微博官方版 App，进入「**我 → 关注的超话**」页面（超话社区）
2. 启动抓包，然后在该页面**下拉刷新**
3. 停止抓包，在会话记录中搜索关键词 `flowlist`
4. 找到以 `https://api.weibo.cn/2/flowlist` 开头的请求（`flowId` 为 `231093_-_chaohua` 或 `232478_-_super_topic_followed` 均可），复制**完整 URL**

> [!NOTE]
> 脚本只从链接中提取 `gsid`/`aid`/`from`/`s`/`uid` 做鉴权，真正拉取「我关注的全部超话」时会自动改走 `232478_-_super_topic_followed` 专属接口（该列表只含已关注超话，不会混入推荐）。

> [!WARNING]
> - 链接必须包含 `gsid`、`aid`、`from`、`s`、`uid` 字段（脚本靠 `gsid` 保持登录态）。
> - 链接会过期（通常数月），失效后重新抓包即可。
> - 多个账号：分别抓包，得到多个链接后用英文分号 `;` 连接。
> - 若签到遇到鉴权失败，可把抓包请求头里 `Authorization: WB-SUT <值>` 的 `<值>`（形如 `_2A25...`）填入环境变量 `Ocn__Weibo_Auth__Token`。

<a id="deploy"></a>

## 📦 青龙面板部署

### 1. 安装依赖

本脚本**零第三方依赖**，仅用 Python 标准库，无需额外安装依赖（若青龙面板强制要求，可跳过此步）

### 2. 添加脚本

- 打开「脚本管理」→ 点击右上角「+」
- 类型选「空文件」，文件名填 `weibo_chaohua_sign.py`（后缀必须保留）
- 点击确定后，在左侧点击该文件 → 右上角「编辑」
- 将 `weibo_chaohua_sign.py` 的全部代码粘贴进去 → 保存

### 3. 配置环境变量

打开「环境变量」→ 「新建变量」，逐个添加（命名统一采用 `Ocn__Weibo_<功能/渠道>__<参数>` 格式，即 `Ocn` 与 `Weibo` 之间、以及参数名最后一个词之前用双下划线，其余层级分隔用单下划线）：

| 变量名 | 必填 | 自动拆分 | 值 |
| --- | --- | --- | --- |
| `Ocn__Weibo_Card__List` | ✅ | 否 | 抓包得到的 flowlist 链接（多账号用 `;` 分隔） |
| `Ocn__Weibo_Auth__Token` | ❌ | 否 | 客户端签名 `Authorization: WB-SUT` 的 token 值（可选，默认空） |
| `Ocn__Weibo_Sign_Sleep__Min` | ❌ | 否 | 签到间隔最小秒数，默认 5 |
| `Ocn__Weibo_Sign_Sleep__Max` | ❌ | 否 | 签到间隔最大秒数，默认 12 |
| `Ocn__Weibo_Dingtalk__Webhook` | ❌ | 否 | 钉钉机器人 webhook 完整地址 |
| `Ocn__Weibo_Dingtalk__Secret` | ❌ | 否 | 钉钉机器人加签密钥（未设加签则留空） |
| `Ocn__Weibo_Wecom__Webhook` | ❌ | 否 | 企业微信群机器人 webhook（完整 URL 或仅 key） |
| `Ocn__Weibo_Serverchan__Key` | ❌ | 否 | Server酱 SendKey |
| `Ocn__Weibo_Bark__Server` | ❌ | 否 | Bark 推送完整地址（含 device_key，iOS） |
| `Ocn__Weibo_Pushplus__Token` | ❌ | 否 | PushPlus 的 token（微信公众号推送） |
| `Ocn__Weibo_Qmsg__Key` | ❌ | 否 | Qmsg酱 Key（QQ 推送） |
| `Ocn__Weibo_Feishu__Webhook` | ❌ | 否 | 飞书群机器人 webhook 完整地址 |

### 4. 添加定时任务

- 打开「定时任务」→ 「新建任务」
- 命令/脚本填：`task weibo_chaohua_sign.py`
- 定时规则示例：`0 30 8 * * *`（每天 08:30 执行）

### 5. 测试

- 在任务列表找到刚建的任务，点「运行」按钮
- 查看日志，确认能否正常获取超话列表并签到

<a id="notify"></a>

## 🔔 推送通知（可选）

> [!NOTE]
> 所有通知渠道统一命名规范：`Ocn__Weibo_<渠道>__<参数>`（`Ocn` 与 `Weibo` 之间、以及参数名最后一个词之前用双下划线，其余用单下划线），配了哪个推哪个，互不影响，都不配则静默跳过。

### 📊 通知效果示例

推送报告采用与贴吧签到脚本一致的 Markdown 版式：

```text
### ✅ 微博超话签到完成 · 1\/1 账号正常
━━━━━━━━━━━━━━━━━━━━━━
👤 账号1 （uid\: 8495204541）
🔔关注 6 ｜ ✅ 新签 4 ｜ 📌 已签 2 ｜ ⏭️ 跳过 0 ｜ ❌ 失败 0
🎖️ 最长连签 7天
📌 \[1\/6\] 熊出没 —— 今日已签
📌 \[2\/6\] 喜羊羊与灰太狼 —— 今日已签
✅ \[3\/6\] 流浪地球 —— 签到成功（连签7天）
✅ \[4\/6\] 山新 —— 签到成功（连签3天）
✅ \[5\/6\] MTJJ木头 —— 签到成功（连签1天）
✅ \[6\/6\] 罗小黑战记 —— 签到成功（连签1天）
━━━━━━━━━━━━━━━━━━━━━━
📊 合计：关注 6 · 新签 4 · 已签 2 · 跳过 0 · 失败 0
🕐 2026\-12\-18 08\:30\:12
```

- **Server酱 / PushPlus**：走 Markdown 渲染，正文带 `###` 标题与 `\/`、`\_`、`\[` 等转义（上面示例即 md 原文）
- **钉钉 / 企业微信 / 飞书 / Qmsg酱 / Bark**：走纯文本，版式相同但不带转义符和 `###`，直接可读
- 图标含义：✅ 本次新签成功 ｜ 📌 今日已签 ｜ ⏭️ 跳过 ｜ ❌ 失败
- 「🎖️ 最长连签」取本次所有新签里最大的连签天数；全部已签时显示 `—`

### 通知变量一览表

| 变量名 | 渠道 | 必填 | 填什么 | 值示例 |
| --- | --- | --- | --- | --- |
| `Ocn__Weibo_Dingtalk__Webhook` | 钉钉 | ✅（用钉钉时） | 机器人 webhook 完整地址 | `https://oapi.dingtalk.com/robot/send?access_token=xxx` |
| `Ocn__Weibo_Dingtalk__Secret` | 钉钉 | 加签时必填 | 机器人「加签」的密钥 | `SECxxxxxxxxxxxxxxxx` |
| `Ocn__Weibo_Wecom__Webhook` | 企业微信 | ✅（用企微时） | 机器人 webhook 完整地址或仅 key | `https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxx` |
| `Ocn__Weibo_Serverchan__Key` | Server酱 | ✅（用方糖时） | SendKey | `SCTxxxxx` 或 `sctp...` |
| `Ocn__Weibo_Bark__Server` | Bark | ✅（用 Bark 时） | 完整推送地址（含 device_key） | `https://api.day.app/你的device_key` |
| `Ocn__Weibo_Pushplus__Token` | PushPlus | ✅（用 PushPlus 时） | token | `xxxxxxxxxxxxxxxx` |
| `Ocn__Weibo_Qmsg__Key` | Qmsg酱 | ✅（用 Qmsg 时） | Key | `xxxxxxxxxxxx` |
| `Ocn__Weibo_Feishu__Webhook` | 飞书 | ✅（用飞书时） | 群机器人 webhook 完整地址 | `https://open.feishu.cn/open-apis/bot/v2/hook/xxx` |

### 如何添加通知变量

无论哪个渠道，添加方式都一样，**每个参数单独建一个变量**：

1. 青龙面板 → 「环境变量」→ 右上角「新建变量」
2. **名称**：填对应的完整变量名（如 `Ocn__Weibo_Dingtalk__Webhook`）
3. **值**：填 webhook 地址 / 密钥 / SendKey
4. **备注**：可留空
5. **自动拆分**：一律选「**否**」（不要选是，否则多账号的 `;` 分隔链接会被错误拆分）
6. 点「确定」保存

> [!TIP]
> 配置完通知变量后，**无需额外重启**，下次定时任务运行时会自动读取。
> 想同时用多个渠道，就分别新建各自的变量即可；一个都不配，脚本会静默跳过推送，不影响签到。

#### 钉钉机器人

1. 钉钉群 → 群设置 → 智能群助手 → 添加机器人 → 自定义
2. 复制 webhook 地址，新建变量 `Ocn__Weibo_Dingtalk__Webhook`，值为该完整地址
3. 安全设置若选「加签」，把密钥（`SEC` 开头）再新建一个变量 `Ocn__Weibo_Dingtalk__Secret` 填入；若选「自定义关键词」，关键词设为 `微博超话` 即可，无需填 Secret

#### 企业微信群机器人

1. 企业微信群 → 群机器人 → 添加机器人 → 复制 webhook 地址
2. 新建变量 `Ocn__Weibo_Wecom__Webhook`，支持填完整 URL 或仅填 `key`（脚本会自动补全域名）

#### Server酱（微信推送）

1. 打开 [sct.ftqq.com](https://sct.ftqq.com)，微信扫码登录
2. 获取 SendKey，新建变量 `Ocn__Weibo_Serverchan__Key` 填入（`sctp` 开头的方糖专属通道会自动识别）

#### Bark（iOS 推送）

1. 在 App Store 安装 [Bark](https://apps.apple.com/app/bark-customed-notifications/id1403753865)
2. 打开 Bark 获取推送地址（形如 `https://api.day.app/你的device_key`）
3. 新建变量 `Ocn__Weibo_Bark__Server`，值为该完整地址

#### PushPlus（微信公众号推送）

1. 打开 [pushplus.plus](https://www.pushplus.plus)，微信扫码登录
2. 在「发送消息」页获取你的 token
3. 新建变量 `Ocn__Weibo_Pushplus__Token`，值为该 token

#### Qmsg酱（QQ 推送）

1. 打开 [qmsg.zendee.cn](https://qmsg.zendee.cn)，QQ 登录
2. 获取 Key，新建变量 `Ocn__Weibo_Qmsg__Key` 填入

#### 飞书群机器人

1. 飞书群 → 设置 → 群机器人 → 添加机器人 → 自定义机器人
2. 复制 webhook 地址，新建变量 `Ocn__Weibo_Feishu__Webhook`，值为该完整地址

---

<a id="faq"></a>

## ❓ 常见问题

**Q：日志提示「缺少必需参数 gsid/aid/from/s」？**

A：抓包链接没复制完整，重新抓包并复制整个 URL。

**Q：日志提示「登录失效（gsid 过期）」？**

A：抓包链接过期，重新抓包替换 `Ocn__Weibo_Card__List`。

**Q：提示「签到失败」？**

A：微博风控，脚本无法绕过；去 App 手动签一次通常可恢复。若持续失败，可补填 `Ocn__Weibo_Auth__Token`（抓包请求头里的 `WB-SUT` 值）重试。

**Q：获取到 0 个超话？**

A：确认已关注超话，且抓包链接来自「关注的超话」页面的刷新请求。

**Q：提示「响应为 br 压缩但环境缺少 brotli 库」？**

A：极少数情况下微博会返回 br 压缩响应，在青龙面板依赖管理里安装 Python 依赖 `brotli` 即可。

**Q：新签和已签会不会统计反？**

A：不会。接口在「今天已签到」时返回 `errcode=382004` / `msg=今天已签到`，在「本次签到成功」时返回 `result=1` 且 `button.name=连签N天`，脚本按这两个明确字段区分。注意 `ext_button.name` 在新签成功时同样是「已签」，不能拿它判断状态（旧版 bug 即源于此）。

<a id="disclaimer"></a>

## ⚖️ 免责声明

本脚本仅用于个人学习与自动化，请勿用于任何违规用途。使用前请遵守微博平台用户协议，自行承担因自动化操作可能导致的账号风险。
