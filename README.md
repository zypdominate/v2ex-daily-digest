# V2EX 每日精选

每天定时抓取 V2EX 刚过去一整天（北京时间自然日）的主题，用 AI 打分、分类、摘要，生成纯静态 HTML 站点并托管在 GitHub Pages。

- 公开站点：`site/`（只含 `index.html` + `<日期>/report.html` + `<日期>/report.md`）
- 本地数据：`data/`（含 `topics.json` 帖子正文全文与 API 缓存，已在 `.gitignore` 中排除）
- 定时工作流：`.github/workflows/daily.yml`（每天北京时间 00:10 汇总昨天，也可在 Actions 页面手动触发）

## 你在 GitHub 上要做的 4 步

1. **新建公开仓库**：仓库名随意，例如 `v2ex-daily-digest`。公开仓库才能免费用 GitHub Pages（Pages 站点永远是公开的）。
2. **推送本目录到 `main` 分支**：本地已初始化并完成了首次提交，直接关联远端推送即可：
   ```bash
   cd v2ex-daily-digest
   git remote add origin https://github.com/<你的用户名>/v2ex-daily-digest.git
   git push -u origin main
   ```
   若是从零新建的副本，先执行 `git init -b main && git add . && git commit -m "init"` 再推送。
3. **配置 3 个 Secrets**：仓库 → `Settings` → `Secrets and variables` → `Actions` → `New repository secret`：

   | Name | 说明 |
   | --- | --- |
   | `MODEL_BASE_URL` | OpenAI 兼容接口地址，例如 `https://api.deepseek.com/v1` |
   | `MODEL_API_KEY` | 模型 API Key |
   | `MODEL_NAME` | 模型名，例如 `deepseek-chat` |

   本地运行时脚本同时兼容 `MIDSCENE_MODEL_*` 命名，方便复用已有的 `.env`。
4. **开启 Pages**：仓库 → `Settings` → `Pages` → `Build and deployment` → Source 选 `Deploy from a branch`，Branch 选 `main`、目录保持默认 `/ (root)` → Save。

   站点文件在 `site/` 子目录下，Pages 以仓库根发布时，访问地址是 `https://<你的用户名>.github.io/<仓库名>/site/`，单篇报告是 `https://<你的用户名>.github.io/<仓库名>/site/<日期>/report.html`。仓库根目录的 `index.html` 不存在，根路径会显示 README 渲染页，从 `/site/` 进入即可；若想让根路径直接是站点首页，可在 Pages 目录选项中自定义选 `/site`（若 UI 提供该选项）。

配置完成后，点击 `Actions` → `V2EX Daily Digest` → `Run workflow` 先手动跑一次，确认绿色通过、页面能打开，之后就每天自动更新，本机可以关机。

## 本地运行

```bash
pip install -r requirements.txt
cp .env.example .env   # 填入 3 个模型变量
python generate.py
```

常用参数：

```bash
python generate.py                          # 默认汇总「昨天」整天（北京时间）
python generate.py --day 2026-12-27         # 指定某一整天，补跑/重生成
python generate.py --no-ai                  # 不调用模型，零成本预览抓取结果
python generate.py --hours 48 --top 25      # 滚动窗口模式（手动探索用）
python generate.py --nodes python,create    # 只看指定节点
python generate.py --site /tmp/site         # 指定站点输出目录
```

## 合规说明

V2EX 提供公开只读 API（`/api/topics/hot.json`、`latest.json`、`show.json?node_name=...`），无需登录、无需 token，配额 600 次/小时/IP，响应经 CDN 缓存。脚本只发 GET、不带 Cookie、不抓 HTML 页面、不触碰 `robots.txt` 里 Disallow 的路径；请求串行、固定间隔 1.5 秒，剩余配额低于 60 即停止抓取，异常按 `Retry-After` 退避。全程无账号登录态，不存在封号问题。

公开页面只发布标题、原帖链接、节点/回复数、AI 摘要与评分，不发布帖子正文全文；内容版权归原作者所有。
