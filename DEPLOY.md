# 部署到 GitHub Pages + Actions（个人操作清单）

这份文档记录仓库 owner 在 GitHub 上需要手动完成的配置，与项目功能说明分开。

## 1. 新建仓库

在 GitHub 新建公开仓库，例如 `v2ex-daily-digest`。Free 计划必须公开才能使用 Pages，且 Pages 站点本身永远是公开的。

## 2. 推送代码

```bash
cd v2ex-daily-digest
git remote add origin https://github.com/<你的用户名>/v2ex-daily-digest.git
git push -u origin main
```

从零新建的副本：先 `git init -b main && git add . && git commit -m "init"` 再推送。

## 3. 配置 Secrets

仓库 → `Settings` → `Secrets and variables` → `Actions` → **Secrets** 标签 → `New repository secret`（仓库级，不是 environment secrets）：

| Name | 说明 |
| --- | --- |
| `MODEL_BASE_URL` | OpenAI 兼容接口地址，例如 `https://api.deepseek.com/v1` |
| `MODEL_API_KEY` | 模型 API Key |
| `MODEL_NAME` | 模型名，例如 `deepseek-chat` |

脚本同时兼容 `MIDSCENE_MODEL_*` 命名，方便本地复用已有 `.env`。

## 4. 开启 Pages

仓库 → `Settings` → `Pages` → `Build and deployment` → Source 选 `Deploy from a branch`，Branch 选 `main`、目录保持默认 `/ (root)` → Save。

站点文件位于 `site/` 子目录，以仓库根发布时的访问地址：

- 索引：`https://<你的用户名>.github.io/<仓库名>/site/`
- 单篇报告：`https://<你的用户名>.github.io/<仓库名>/site/<日期>/report.html`

仓库根没有 `index.html`，根路径显示 README 渲染页，从 `/site/` 进入即可；若 Pages 的目录选项中提供 `/site`，也可以改选它让根路径直接是站点首页。

## 5. 首次验证

`Actions` → `V2EX Daily Digest` → `Run workflow` 手动跑一次，确认绿色通过、页面能打开。之后每天北京时间 00:23 自动汇总刚过去一整天，并补齐最近 3 天缺失的报告（GitHub Actions 定时可能延迟或漏触发），本机可以关机。
