# V2EX 每日精选

每天定时抓取 V2EX 刚过去一整天（北京时间自然日）的主题，用 AI 打分、分类、摘要，生成纯静态 HTML 站点并托管在 GitHub Pages。

- 公开站点：`site/`（只含 `index.html` + `<日期>/report.html` + `<日期>/report.md`）
- 本地数据：`data/`（含 `topics.json` 帖子正文全文与 API 缓存，已在 `.gitignore` 中排除）
- 定时工作流：`.github/workflows/daily.yml`（每天北京时间 00:10 汇总昨天，也可在 Actions 页面手动触发）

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

模型配置读取 `MODEL_BASE_URL` / `MODEL_API_KEY` / `MODEL_NAME`，同时兼容 `MIDSCENE_MODEL_*`。

## 文档

- [DEPLOY.md](DEPLOY.md)：在 GitHub 上配置仓库、Secrets 与 Pages 的操作清单。

## 合规说明

V2EX 提供公开只读 API（`/api/topics/hot.json`、`latest.json`、`show.json?node_name=...`），无需登录、无需 token，配额 600 次/小时/IP，响应经 CDN 缓存。脚本只发 GET、不带 Cookie、不抓 HTML 页面、不触碰 `robots.txt` 里 Disallow 的路径；请求串行、固定间隔 1.5 秒，剩余配额低于 60 即停止抓取，异常按 `Retry-After` 退避。全程无账号登录态，不存在封号问题。

公开页面只发布标题、原帖链接、节点/回复数、AI 摘要与评分，不发布帖子正文全文；内容版权归原作者所有。
