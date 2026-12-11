# 每日经济形势简报机器人

每天北京时间早上 8:00，自动在云端抓取隔夜市场行情、国内外宏观数据、A股行业板块、
财经要闻和大佬动态，生成一份中文简报，推送到你的**邮箱**和/或**飞书/企业微信/钉钉群**，
同时生成一个手机可看的网页存档。

**电脑完全不用开机。** 机器人跑在 GitHub 的服务器上（免费），你只负责收消息。

---

## 它每天给你什么

一份 1 分钟能读完的简报，包含：

| 板块 | 内容 |
| --- | --- |
| 一句话总览 | 例如「隔夜美股普跌、A股全线走弱；11月 CPI 同比 0.6%、制造业PMI 49.4」 |
| 解读 | 风险偏好、利率汇率、大宗商品三条线索的连贯判断 |
| 核心要点 | 4–5 条，把当天最该知道的数字摊开 |
| 市场行情 | A股/港股、隔夜美股、汇率、原油黄金铜 |
| 行业板块 | 东方财富行业涨跌幅排行：领涨 4 个、领跌 3 个，附主力净流入 |
| 国内宏观 | CPI、PPI、制造业PMI、M2 同比 |
| 海外宏观 | 美国10年期国债收益率、CPI 同比、失业率、新增非农、美联储基准利率 |
| 要闻 | 10 条，带原文链接，按中国/美国/全球均衡挑 |
| 大佬动态 | 黄仁勋、马斯克、鲍威尔、雷军等人物相关新闻，优先商业语境 |
| 今日关注 | 今天该盯什么 |
| 总结 | 3–4 句收尾：盘面与结构 → 外部变量 → 一个判断 + 一个风险点 |

数据来源全部是公开免 Key 接口：东方财富（行情 / 宏观 / 新闻）、
新浪（行情备用 / 新闻）、Google 新闻 RSS、FRED（美国宏观）、
美国财政部（10 年期国债收益率备用）。不需要注册任何数据服务。

行情有两个互相独立的源（东方财富 + 新浪），宏观有两套（东财数据中心 + FRED），
美国 10 年期国债收益率还有官方备用源（财政部收益率曲线），新闻有三个源。
任意一个活着就能出简报；都挂掉时还会沿用上一次成功的数据，
并在简报里明确标注，不会给你一份空白页。

---

## 5 分钟上线

### 第 1 步：新建一个 GitHub 仓库

1. 打开 <https://github.com/new>
2. Repository name 随便填，比如 `econ-briefing`
3. 仓库可见性：
   - 只想收邮件/群消息 → 选 **Private** 就行
   - 还想要手机网页版（第 6 步的 GitHub Pages）→ 免费账号必须选 **Public**
     （私有仓库开 Pages 需要 GitHub Pro；仓库里没有密码，密钥只存在 Actions Secrets 里）
4. 点 **Create repository**

> 没有 GitHub 账号？先注册，免费。整个方案不需要信用卡。

### 第 2 步：把文件传上去

在本文件夹里，把这些内容全部上传到仓库根目录（网页上点 **Add file → Upload files**，
把文件夹拖进去即可，`.github` 这个隐藏文件夹也要一起传）：

```
main.py
config.json
econbot/
fixtures/
tests/
docs/
.github/workflows/daily-briefing.yml
README.md
.gitignore
```

上传后点 **Commit changes**。

> 用命令行更省事：`git init && git add . && git commit -m init && git push`
>
> 网页上传时 `.github` 是隐藏文件夹，可能拖不进去。那就用网页的
> **Add file → Create new file**，文件名直接输入
> `.github/workflows/daily-briefing.yml`（斜杠会自动建目录），
> 再把该文件内容整段粘进去，点 Commit 即可。

### 第 3 步：配置推送渠道（Secrets）

进入仓库 **Settings → Secrets and variables → Actions → New repository secret**，
按下表添加。**只配一种也能用**，配几种就发几种。

| Secret 名称 | 填什么 | 举例 |
| --- | --- | --- |
| `SMTP_HOST` | 邮箱服务商 SMTP 地址 | `smtp.qq.com` / `smtp.163.com` / `smtp.gmail.com` |
| `SMTP_PORT` | 端口（465 走 SSL，587 走 STARTTLS） | `465` |
| `SMTP_USER` | 你的完整邮箱地址 | `you@qq.com` |
| `SMTP_PASS` | **授权码**，不是登录密码 | `abcdabcdabcdabcd` |
| `MAIL_FROM` | 发件人地址，一般同 `SMTP_USER` | `you@qq.com` |
| `MAIL_TO` | 收件人，多个用英文逗号隔开 | `you@qq.com,you@163.com` |
| `FEISHU_WEBHOOK` | 飞书群机器人 webhook | `https://open.feishu.cn/open-apis/bot/v2/hook/xxx` |
| `WECOM_WEBHOOK` | 企业微信群机器人 webhook | `https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxx` |
| `DINGTALK_WEBHOOK` | 钉钉群机器人 webhook | `https://oapi.dingtalk.com/robot/send?access_token=xxx` |
| `DINGTALK_SECRET` | 钉钉「加签」密钥（如果开了加签） | `SECxxx` |
| `LLM_API_KEY` | 可选，大模型 Key（OpenAI 兼容接口） | `sk-xxx` |

**QQ 邮箱授权码怎么拿**：QQ邮箱网页 → 设置 → 账号 → 开启「POP3/SMTP服务」→
按提示发短信 → 得到 16 位授权码。163 邮箱同理（设置 → POP3/SMTP/IMAP）。
Gmail 需要开两步验证后生成「应用专用密码」。

**飞书群机器人怎么拿**：在飞书群里 → 设置 → 群机器人 → 添加机器人 → 自定义机器人 →
复制 webhook 地址（安全设置里如果勾了「签名校验」，本项目暂不支持，建议只选「自定义关键词」，
关键词填「简报」）。

### 第 4 步：先手动跑一次

仓库顶部 **Actions → 每日经济形势简报 → Run workflow**。
先保持 `selftest` 不勾，直接运行。

- ✅ 绿色勾：去邮箱/群里看看，应该已经收到今天的简报
- ❌ 红色叉：点进日志，找 `❌` 或 `[warn]` 那几行

如果只想先检查数据源通不通，勾上 `selftest` 再跑，它只自检、不发消息。

### 第 5 步：确认定时

以后每天 UTC 00:00（**北京时间 08:00**）自动运行。

想改时间：改 `.github/workflows/daily-briefing.yml` 里的 `cron`。
注意 **cron 是 UTC 时间**，北京时间 = UTC + 8：

| 想在北京时间收到 | cron 写 |
| --- | --- |
| 07:30 | `30 23 * * *` |
| **08:00（当前）** | `0 0 * * *` |
| 12:00 | `0 4 * * *` |
| 21:00 | `0 13 * * *` |

### 第 6 步（可选）：手机随时翻看

**前提**：仓库是 **Public**（免费账号的 Pages 只对公开仓库开放）。
不想公开仓库就跳过这一步，邮件和群消息照样能收到完整内容。

仓库 **Settings → Pages** → Source 选 **Deploy from a branch** →
Branch 选 `main`、目录选 **/docs** → Save。

一两分钟后你会拿到一个网址，形如
`https://你的用户名.github.io/econ-briefing/`。
这个地址永远显示最新一期（往期在同一目录下按日期保存，`archive.html` 是总目录）。

**建议**：把 `PAGES_URL` 加到 Settings → Secrets and variables → Actions →
**Variables**（不是 Secrets），值填上面那个网址。这样邮件和群消息里会多一行
「查看完整简报」的链接。

---

## 常见的调整

全部改 `config.json`，改完保存、下一次运行生效，不需要懂代码。

**加一个关注标的**：在 `market_groups` 里找到对应分组，加一行。
`secid` 的规则是「市场编号.代码」，A股上海是 `1.`、深圳是 `0.`，
港股/美股/外汇/商品用 `100.`/`133.` 等前缀：

```json
{"label": "日经225", "secid": "100.N225", "decimals": 2}
```

只填 `secid` 也能用。想让它也有新浪备用源，再加一个 `sina` 字段，
新浪代码的规律是：A股 `sh`/`sz` + 代码、外汇 `fx_s` + 币种对、
外盘期货 `hf_` + 品种、美股和美股指数 `gb_$` + 代码：

```json
{"label": "英镑兑美元", "secid": "119.GBPUSD", "sina": "fx_sgbpusd", "decimals": 4}
```

**改要闻数量**：`max_news`（默认 8）。

**加自己的「今日关注」**（会原样出现在简报里，很适合写「今天 10:00 统计局发布会」）：

```json
"watch_today": ["10:00 国家统计局发布11月经济数据", "20:30 美国11月CPI"]
```

**加新闻关键词**：`keywords` 下的「中国 / 美国 / 全球」三个列表，命中就会打标签，
排序时优先照顾这三类均衡。

**换成大模型写解读**：配好 `LLM_API_KEY` 就会自动用；
模型和接口地址用 Variables 里的 `LLM_BASE_URL`、`LLM_MODEL` 覆盖
（默认 `https://api.deepseek.com/v1` + `deepseek-chat`）。
**没有 Key 也完全能用**，会降级成规则模板（数字结论一样，只是文字没那么活）。
接口报错也自动降级，不会导致当天没简报。

---

## 成本

| 项目 | 费用 |
| --- | --- |
| GitHub Actions | 公开仓库不限量；私有仓库每月 2000 分钟免费。本项目每天约 1 分钟 |
| 数据接口 | 全免费、免 Key |
| 大模型（可选） | 一天一次、约 1k token，DeepSeek 大概几分钱 |
| 邮箱 / 群机器人 | 免费 |

---

## 常见问题

**收不到邮件？**
先看 Actions 日志里有没有「邮件 ✓」。有 ✓ 却收不到，检查垃圾箱、把发件人加白名单；
QQ 邮箱若用登录密码而非授权码会报 `SMTPAuthenticationError`。

**日志显示「邮件 ✗ 未配置」？**
说明 Secrets 名字写错或没保存。Secrets 区分大小写，必须是 `SMTP_HOST` 这种全大写。

**日志显示「已改用新浪行情」？**
正常。东方财富和新浪是两个独立的行情源，一个不通时自动切到另一个，简报内容不受影响。

**某天数字是「沿用上次成功数据」？**
说明当天某个数据源临时挂了，机器人自动用了上一次的缓存并标注出来，
不会给你一份空简报。连续多天出现就看日志里具体哪个源失败。

**定时没跑？**
GitHub 的定时任务在整点高峰会延迟几分钟到二十分钟，属正常。
另外：**仓库连续 60 天没有任何提交，GitHub 会自动停用定时任务**。
本机器人每天会往 `docs/` 提交网页存档，只要网页存档在更新就不会触发休眠；
若你关掉了 `--publish`，记得偶尔手动跑一次。

**能不能只看不推？**
可以，不配任何 Secret，机器人每天仍会生成网页存档（`docs/`），
相当于一个自动更新的经济数据看板。

**数据准不准？**
行情来自东方财富 / 新浪的公开接口，宏观来自官方发布口径（FRED / 东财数据中心），
一般延迟 0–15 分钟；宏观数据是「最新一期」，不是当天发布值。
简报里的判断是自动生成的，**仅供参考，不构成投资建议**。

**不想用 GitHub 行不行？**
行。任何能跑 Python 3.9+ 且能联网的地方都可以：云服务器加一条 cron、
家里的 NAS、树莓派、群晖 Docker 都行，命令就是 `python main.py --publish`。
之所以推荐 GitHub Actions，是因为它免费、不用维护、不用一直开机。

---

## 本地跑 / 改代码

```bash
python main.py --demo --dry-run      # 离线示例数据，看排版效果（不联网）
python main.py --selftest            # 逐个数据源自检
python main.py --dry-run             # 真实抓取但不推送
python main.py --publish             # 真实抓取 + 推送 + 生成 docs/ 网页
python -m unittest discover -s tests -v   # 跑测试
```

零第三方依赖，只用 Python 标准库，所以不需要 `pip install` 任何东西。

## 目录结构

```
main.py                  入口：采集 → 摘要 → 渲染 → 推送
config.json              你唯一需要改的配置
econbot/
  collect.py             数据采集（行情 / 国内宏观 / 海外宏观 / 新闻）
  summarize.py           生成文字（大模型优先，失败降级规则模板）
  render.py              Markdown / 网页 / 邮件 / 群消息 四种排版
  deliver.py             邮件、飞书、企业微信、钉钉推送
  store.py               上次成功数据缓存（断源兜底）
  http.py                极简 HTTP 封装
  config.py              配置合并
  fixtures.py            离线回放用的假网络层
fixtures/demo_payloads.json  真实接口响应样本（演示与离线测试用）
tests/test_pipeline.py   19 项离线测试
docs/                    网页存档（已附带一份真实样例，之后每天自动更新）
data/                    上次成功数据（首次运行后生成）
```

`docs/index.html` 是当前最新一期，可以直接双击打开看效果。
