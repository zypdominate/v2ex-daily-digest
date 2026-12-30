# V2EX 每日精选

每天定时抓取 V2EX 刚过去一整天（北京时间自然日）的主题，用 AI 打分、分类、摘要，生成纯静态 HTML 站点并托管在 GitHub Pages。

- 在线站点：[zypdominate.github.io/v2ex-daily-digest/site/](https://zypdominate.github.io/v2ex-daily-digest/site/)
- 公开站点：`site/`（只含 `index.html` + `<日期>/report.html` + `<日期>/report.md`）
- 本地数据：`data/`（含 `topics.json` 帖子正文全文与 API 缓存，已在 `.gitignore` 中排除）
- 定时工作流：`.github/workflows/daily.yml`（每天北京时间 00:23 汇总昨天，并自动补齐最近 3 天缺失的报告；也可在 Actions 页面手动触发）

## 本地运行

不需要 GitHub 仓库、Actions 或 Pages，只要 Python 3.10+ 和一个 OpenAI 兼容的模型接口。

**1. 安装依赖**

```bash
pip install -r requirements.txt
```

**2. 配置模型**

```bash
cp .env.example .env
```

在 `.env` 中填入三项：

| 变量 | 示例 |
| --- | --- |
| `MODEL_BASE_URL` | `https://api.deepseek.com/v1` |
| `MODEL_API_KEY` | 你的 API Key |
| `MODEL_NAME` | `deepseek-chat` |

脚本启动时自动读取当前目录下的 `.env`，**已存在的环境变量优先**（可直接用 `export` / `set` 覆盖）；同时兼容 `MIDSCENE_MODEL_*` 命名。只抓取不打分时无需配置模型，加 `--no-ai` 即可。

**3. 生成报告**

```bash
python generate.py                          # 默认汇总「昨天」整天（北京时间）
python generate.py --day 2026-12-27         # 指定某一整天，补跑/重生成
python generate.py --catch-up 3             # 补生成最近 3 天内缺失的日报
python generate.py --no-ai                  # 不调用模型，零成本预览抓取结果
python generate.py --hours 48 --top 25      # 滚动窗口模式（手动探索用）
python generate.py --nodes python,create    # 只看指定节点
python generate.py --site /tmp/site         # 指定站点输出目录
```

产物分两处：

- `site/<日期>/report.html`、`report.md` 与 `site/index.html` —— 报告与索引，可直接在浏览器打开；
- `data/<日期>/cache/`、`data/topics.json` —— API 原始响应与含帖子正文全文的结构化数据，仅供本地分析，已被 `.gitignore` 排除。

如需每天自动在云端生成并发布到 GitHub Pages，见 [DEPLOY.md](DEPLOY.md)。

## 合规说明

V2EX 提供公开只读 API（`/api/topics/hot.json`、`latest.json`、`show.json?node_name=...`），无需登录、无需 token，配额 600 次/小时/IP，响应经 CDN 缓存。脚本只发 GET、不带 Cookie、不抓 HTML 页面、不触碰 `robots.txt` 里 Disallow 的路径；请求串行、固定间隔 1.5 秒，剩余配额低于 60 即停止抓取，异常按 `Retry-After` 退避。全程无账号登录态，不存在封号问题。

公开页面只发布标题、原帖链接、节点/回复数、AI 摘要与评分，不发布帖子正文全文；内容版权归原作者所有。
