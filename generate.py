"""V2EX 每日精选：只读公开 API → AI 打分摘要 → 生成静态站点。

用法::

    python generate.py                       # 默认汇总「昨天」整天（北京时间）
    python generate.py --day 2026-12-27      # 指定某一整天
    python generate.py --catch-up 3          # 补生成最近 3 天内缺失的日报
    python generate.py --no-ai               # 只抓取排序，不调用 AI
    python generate.py --hours 48 --top 25   # 滚动窗口模式（手动探索用）
    python generate.py --site /path/to/site  # 指定站点输出目录

环境变量（AI 打分必需，OpenAI 兼容接口）::

    MODEL_BASE_URL   # 例如 https://api.deepseek.com/v1
    MODEL_API_KEY
    MODEL_NAME       # 例如 deepseek-chat

同时兼容 MIDSCENE_MODEL_* 命名，方便从已有 .env 直接复用。

抓取只发 GET、不带 Cookie、不登录、不读 HTML 页面、不碰 robots.txt 里 Disallow 的路径；
请求串行 + 固定间隔，响应头 ``x-rate-limit-remaining`` 低于 :data:`MIN_REMAINING` 即停。
站点只发标题 + 原帖链接 + AI 摘要，不含帖子正文全文和 API 缓存。
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

#: 中国不实行夏令时，固定 UTC+8 即可，避免 Windows 缺 tzdata 的问题
TZ = timezone(timedelta(hours=8))

# ── 抓取 ─────────────────────────────────────────────────────────────────────

API_BASE = "https://www.v2ex.com/api"

#: 标明用途的 UA，方便站方识别；不伪装成浏览器，也不带任何登录态
USER_AGENT = "v2ex-daily-digest/1.0 (personal daily digest; python-requests)"

#: 相邻两次请求之间的间隔（秒）
REQUEST_DELAY = 1.5

#: 响应头 ``x-rate-limit-remaining`` 低于该值就停止抓取，留足余量
MIN_REMAINING = 60

#: 单个节点最多翻几页（每页 10 条），翻过时间窗即提前停止
MAX_PAGES = 3

#: 关注节点 → 热度权重。数据表保持一项一行
NODE_WEIGHTS = {
    "programmer": 1.2,
    "python": 1.3,
    "create": 1.3,
    "share": 1.0,
    "macos": 1.1,
    "apple": 1.0,
    "claude": 1.2,
    "openai": 1.2,
    "cursor": 1.2,
    "agent": 1.2,
    "ml": 1.1,
    "github": 1.1,
    "docker": 1.0,
    "linux": 1.0,
    "rust": 1.0,
    "go": 1.0,
    "js": 1.0,
    "security": 1.1,
    "cloud": 1.0,
    "career": 0.9,
    "qna": 0.8,
    "deals": 0.9,
    "life": 0.6,
}

#: 不进报告的节点（付费推广位）
SKIP_NODES = {"promotions"}

#: 送进模型的正文长度上限，控制 token 成本
CONTENT_LIMIT = 500

#: 进入精选的最低 AI 评分（低于该分值的只留在「全部候选」里）
MIN_SCORE = 3

#: 公开页面的来源声明：站点只发标题 + 原帖链接 + AI 摘要，不发正文全文
SOURCE_NOTE = "内容来自 V2EX 公开 API，版权归原作者所有；摘要与评分由 AI 生成，仅供参考。点击标题可跳转原帖。"

# ── AI ───────────────────────────────────────────────────────────────────────

CATEGORIES = ["AI 与大模型", "开发工具", "编程语言与框架", "开源与项目", "工程实践", "数码与系统", "职业与求职", "资源与优惠", "生活与闲聊", "其他"]

SCORE_PROMPT = """你是技术社区的值班编辑。下面是 V2EX {window} 的主题列表（JSON 数组）。
请为每个主题判断对技术读者的价值，并输出 JSON 数组，元素顺序与输入一致，每项字段：
- id: 与输入相同的整数
- score: 1-5 的整数。5=原创、有实操价值或信息密度高；3=有讨论价值但信息一般；1=闲聊、求助、纯推广
- category: 从 {categories} 中选一个，必须原样照抄
- summary: 不超过 60 字的中文摘要，说清这条在讲什么
- reason: 不超过 30 字，说明为什么值得看（或为什么不值得）

每一项都必须包含全部 4 个字段，summary 与 reason 不能为空。
只输出 JSON 数组本身，不要代码块标记，不要任何多余文字。

主题列表：
{payload}"""

OVERVIEW_PROMPT = """下面是今天精选的 V2EX 主题摘要（JSON 数组）。请用 3-5 条要点总结今天社区在聊什么，
每条不超过 50 字，直接输出无序列表（每行以 "- " 开头），不要标题和多余说明。

{payload}"""


def load_dotenv(path: Path = Path(".env")) -> None:
    """把 .env 的键值载入 os.environ，已存在的真实环境变量优先。"""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))


@dataclass
class ModelConfig:
    base_url: str
    api_key: str
    model_name: str

    @classmethod
    def from_env(cls) -> ModelConfig:
        def pick(*names: str) -> str:
            for name in names:
                value = os.environ.get(name, "").strip()
                if value:
                    return value
            return ""

        return cls(
            base_url=pick("MODEL_BASE_URL", "MIDSCENE_MODEL_BASE_URL"),
            api_key=pick("MODEL_API_KEY", "MIDSCENE_MODEL_API_KEY"),
            model_name=pick("MODEL_NAME", "MIDSCENE_MODEL_NAME"),
        )

    @property
    def ready(self) -> bool:
        return bool(self.base_url and self.api_key and self.model_name)


@dataclass
class Topic:
    id: int
    title: str
    url: str
    node: str
    node_title: str
    author: str
    replies: int
    created: int
    created_text: str
    content: str
    hot: bool = False
    weight: float = 1.0
    score: int = 0
    category: str = ""
    summary: str = ""
    reason: str = ""

    @classmethod
    def from_api(cls, raw: dict[str, Any], *, hot: bool = False) -> Topic:
        node = raw.get("node") or {}
        member = raw.get("member") or {}
        name = str(node.get("name") or "")
        created = int(raw.get("created") or 0)
        return cls(
            id=int(raw["id"]),
            title=str(raw.get("title") or "").strip(),
            url=str(raw.get("url") or f"https://www.v2ex.com/t/{raw['id']}"),
            node=name,
            node_title=str(node.get("title") or name),
            author=str(member.get("username") or ""),
            replies=int(raw.get("replies") or 0),
            created=created,
            created_text=datetime.fromtimestamp(created, TZ).strftime("%m-%d %H:%M") if created else "",
            content=str(raw.get("content") or "").strip(),
            hot=hot,
            weight=NODE_WEIGHTS.get(name, 1.0),
        )

    @property
    def heat(self) -> float:
        """未过 AI 之前的粗排热度：回复数为主，热门榜与节点权重做修正。"""
        return (self.replies + 1) * self.weight * (1.5 if self.hot else 1.0)

    def payload(self) -> dict[str, Any]:
        body = re.sub(r"\s+", " ", self.content)[:CONTENT_LIMIT]
        return {"id": self.id, "node": self.node_title, "title": self.title, "replies": self.replies, "content": body}


class V2exClient:
    """只读 API 客户端：串行请求、固定间隔、尊重配额、失败退避重试。"""

    def __init__(self, cache_dir: Path, *, use_cache: bool = True, delay: float = REQUEST_DELAY) -> None:
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.cache_dir = cache_dir
        self.use_cache = use_cache
        self.delay = delay
        self.remaining: int | None = None
        self.calls = 0
        self.cache_hits = 0

    def get(self, path: str, **params: Any) -> list[dict[str, Any]]:
        cache_file = self.cache_dir / self._cache_name(path, params)
        if self.use_cache and cache_file.is_file():
            self.cache_hits += 1
            return json.loads(cache_file.read_text(encoding="utf-8"))

        if self.remaining is not None and self.remaining < MIN_REMAINING:
            print(f"  配额余量 {self.remaining} 低于阈值 {MIN_REMAINING}，停止抓取", flush=True)
            return []

        data = self._request(path, params)
        if self.use_cache:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        time.sleep(self.delay)
        return data

    def _request(self, path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        url = f"{API_BASE}/{path.lstrip('/')}"
        for attempt in range(3):
            resp = self.session.get(url, params=params, timeout=30)
            self.calls += 1
            remaining = resp.headers.get("x-rate-limit-remaining")
            if remaining is not None and remaining.isdigit():
                self.remaining = int(remaining)

            if resp.status_code == 200:
                data = resp.json()
                return data if isinstance(data, list) else []
            if resp.status_code in (403, 429) or resp.status_code >= 500:
                wait = float(resp.headers.get("retry-after") or 5 * (attempt + 1))
                print(f"  {path} HTTP {resp.status_code}，{wait:.0f}s 后重试", flush=True)
                time.sleep(wait)
                continue
            print(f"  {path} HTTP {resp.status_code}，跳过", flush=True)
            return []
        return []

    @staticmethod
    def _cache_name(path: str, params: dict[str, Any]) -> str:
        suffix = "_".join(f"{k}-{v}" for k, v in sorted(params.items()))
        stem = path.replace("/", "_").replace(".json", "")
        return f"{stem}_{suffix}.json" if suffix else f"{stem}.json"


def collect(client: V2exClient, *, since: int, until: int, nodes: list[str], max_pages: int = MAX_PAGES) -> dict[int, Topic]:
    """汇总热门榜 + 最新列表 + 关注节点，只保留 ``[since, until)`` 内的主题。"""
    topics: dict[int, Topic] = {}

    def add(raw: dict[str, Any], *, hot: bool = False) -> None:
        if raw.get("deleted") or (raw.get("node") or {}).get("name") in SKIP_NODES:
            return
        created = int(raw.get("created") or 0)
        if not since <= created < until:
            return
        topic = Topic.from_api(raw, hot=hot)
        existing = topics.get(topic.id)
        if existing is None:
            topics[topic.id] = topic
        else:
            existing.hot = existing.hot or hot

    for raw in client.get("topics/hot.json"):
        add(raw, hot=True)
    for raw in client.get("topics/latest.json"):
        add(raw)

    for node in nodes:
        for page in range(1, max_pages + 1):
            batch = client.get("topics/show.json", node_name=node, p=page)
            if not batch:
                break
            for raw in batch:
                add(raw)
            if any(int(raw.get("created") or 0) < since for raw in batch):
                break  # 已翻过时间窗

    return topics


# ── AI 摘要 ──────────────────────────────────────────────────────────────────


def chat(config: ModelConfig, prompt: str, *, max_tokens: int = 2400) -> str:
    """调用 OpenAI 兼容接口；失败抛异常由调用方决定降级。"""
    resp = requests.post(
        f"{config.base_url.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {config.api_key}"},
        json={"model": config.model_name, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens},
        timeout=180,
    )
    resp.raise_for_status()
    return str(resp.json()["choices"][0]["message"].get("content") or "")


def parse_json_array(text: str) -> list[dict[str, Any]]:
    """从模型输出里取出 JSON 数组（容忍 ```json 包裹与前后多余文字）。"""
    cleaned = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = cleaned.find("["), cleaned.rfind("]")
    if start < 0 or end <= start:
        return []
    data = json.loads(cleaned[start : end + 1])
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def normalize_category(text: str) -> str:
    """把模型给的分类对齐回 :data:`CATEGORIES`（模型常把「AI 与大模型」写成「AI与大模型」）。"""
    key = re.sub(r"\s+", "", text or "")
    for category in CATEGORIES:
        if re.sub(r"\s+", "", category) == key:
            return category
    return "其他"


def summarize(config: ModelConfig, topics: list[Topic], *, window: str, batch_size: int = 5) -> int:
    """分批让模型打分与摘要，返回成功打分的条数。单批失败只丢该批，不影响整体。"""
    done = 0
    for start in range(0, len(topics), batch_size):
        chunk = topics[start : start + batch_size]
        payload = json.dumps([t.payload() for t in chunk], ensure_ascii=False)
        prompt = SCORE_PROMPT.format(window=window, categories=" / ".join(CATEGORIES), payload=payload)
        try:
            items = parse_json_array(chat(config, prompt))
        except Exception as exc:  # noqa: BLE001 - 单批失败降级为无摘要
            print(f"  第 {start // batch_size + 1} 批 AI 失败，跳过：{exc}", flush=True)
            continue
        by_id = {int(item["id"]): item for item in items if str(item.get("id", "")).isdigit()}
        for topic in chunk:
            item = by_id.get(topic.id)
            if not item:
                continue
            topic.score = max(1, min(5, int(item.get("score") or 0)))
            topic.category = normalize_category(str(item.get("category") or ""))
            # 模型偶尔漏字段，用正文开头兜底，保证报告里每条都有摘要
            topic.summary = str(item.get("summary") or "").strip() or re.sub(r"\s+", " ", topic.content)[:60]
            topic.reason = str(item.get("reason") or "").strip()
            done += 1
        print(f"  AI 已处理 {min(start + batch_size, len(topics))}/{len(topics)}", flush=True)
    return done


def write_overview(config: ModelConfig, topics: list[Topic]) -> list[str]:
    """让模型把精选条目压成 3-5 条今日看点；失败返回空列表。"""
    payload = json.dumps([{"title": t.title, "summary": t.summary or t.title} for t in topics], ensure_ascii=False)
    try:
        text = chat(config, OVERVIEW_PROMPT.format(payload=payload), max_tokens=1200)
    except Exception as exc:  # noqa: BLE001
        print(f"  今日看点生成失败：{exc}", flush=True)
        return []
    return [line.lstrip("-* ").strip() for line in text.splitlines() if line.strip().startswith(("-", "*", "•"))]


# ── 报告 ─────────────────────────────────────────────────────────────────────


def group_by_category(topics: list[Topic]) -> list[tuple[str, list[Topic]]]:
    buckets: dict[str, list[Topic]] = {}
    for topic in topics:
        buckets.setdefault(topic.category or "未分类", []).append(topic)
    return sorted(buckets.items(), key=lambda item: (-len(item[1]), item[0]))


def stars(score: int) -> str:
    return "★" * score + "☆" * (5 - score) if score else "—"


def render_markdown(topics: list[Topic], all_topics: list[Topic], overview: list[str], meta: dict[str, Any]) -> str:
    lines = [f"# V2EX 每日精选 · {meta['date']}", "", f"时间窗 {meta['window']}　候选 {len(all_topics)} 条　AI 评分 {meta['scored']} 条　精选 {len(topics)} 条　API 请求 {meta['calls']} 次（缓存命中 {meta['cache_hits']}）　{', '.join(f'{k} {v}' for k, v in meta['node_counts'].items())}", ""]
    if overview:
        lines += ["## 今日看点", "", *(f"- {item}" for item in overview), ""]

    for category, items in group_by_category(topics):
        lines += [f"## {category}（{len(items)}）", ""]
        for topic in items:
            tag = " `热门`" if topic.hot else ""
            lines.append(f"### [{topic.title}]({topic.url}){tag}")
            lines.append("")
            lines.append(f"{stars(topic.score)}　{topic.node_title}　{topic.replies} 回复　@{topic.author}　{topic.created_text}")
            if topic.summary:
                lines += ["", topic.summary]
            if topic.reason:
                lines += ["", f"> {topic.reason}"]
            lines.append("")

    lines += ["## 全部候选", "", "| 标题 | 节点 | 回复 | 评分 | 时间 |", "| --- | --- | --- | --- | --- |"]
    lines += [f"| [{t.title}]({t.url}) | {t.node_title} | {t.replies} | {stars(t.score)} | {t.created_text} |" for t in all_topics]
    lines += ["", "---", "", SOURCE_NOTE]
    return "\n".join(lines) + "\n"


def render_html(topics: list[Topic], all_topics: list[Topic], overview: list[str], meta: dict[str, Any]) -> str:
    def esc(text: str) -> str:
        return html.escape(text)

    sections = []
    for category, items in group_by_category(topics):
        cards = []
        for topic in items:
            badge = '<span class="hot">热门</span>' if topic.hot else ""
            cards.append(
                f'<div class="card"><a href="{esc(topic.url)}" target="_blank" rel="noopener">{esc(topic.title)}</a>{badge}'
                f'<div class="meta"><span class="stars">{stars(topic.score)}</span>　{esc(topic.node_title)}　'
                f'{topic.replies} 回复　@{esc(topic.author)}　{esc(topic.created_text)}</div>'
                + (f"<p>{esc(topic.summary)}</p>" if topic.summary else "")
                + (f'<p class="reason">{esc(topic.reason)}</p>' if topic.reason else "")
                + "</div>"
            )
        sections.append(f"<h3>{esc(category)}（{len(items)}）</h3>{''.join(cards)}")

    rows = "".join(
        f'<tr><td><a href="{esc(t.url)}" target="_blank" rel="noopener">{esc(t.title)}</a></td>'
        f"<td>{esc(t.node_title)}</td><td>{t.replies}</td><td class=\"stars\">{stars(t.score)}</td><td>{esc(t.created_text)}</td></tr>"
        for t in all_topics
    )
    points = "".join(f"<li>{esc(item)}</li>" for item in overview)
    nodes = "　".join(f"{esc(k)} {v}" for k, v in meta["node_counts"].items())

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>V2EX 每日精选 · {esc(meta['date'])}</title>
<style>
html{{scroll-behavior:smooth}}
body{{font-family:-apple-system,"Segoe UI","PingFang SC",sans-serif;margin:0 auto;max-width:880px;padding:24px;color:#222;line-height:1.6}}
h1{{font-size:22px;margin:0 0 8px}}
.nav{{margin-bottom:14px}}
.nav a{{font-size:13px;color:#1a5fb4;text-decoration:none}}
.nav a:hover{{text-decoration:underline}}
.to-top{{position:fixed;right:20px;bottom:20px;width:38px;height:38px;line-height:36px;text-align:center;border:1px solid #ddd;border-radius:50%;background:#fff;color:#1a5fb4;text-decoration:none;font-size:18px;box-shadow:0 2px 8px rgba(0,0,0,.08)}}
.to-top:hover{{background:#f5f8ff}}
.foot a{{color:#1a5fb4;text-decoration:none;margin-left:12px}}
h3{{font-size:16px;margin:28px 0 8px;padding-left:8px;border-left:3px solid #333}}
.sub{{color:#666;font-size:13px;margin-bottom:16px}}
.card{{border:1px solid #e5e5e5;border-radius:8px;padding:12px 14px;margin-bottom:10px}}
.card>a{{font-size:15px;font-weight:600;color:#1a5fb4;text-decoration:none}}
.card>a:hover{{text-decoration:underline}}
.meta{{color:#777;font-size:12px;margin-top:4px}}
.stars{{color:#e08b00;letter-spacing:1px}}
.hot{{background:#fff3e0;color:#e65100;border-radius:3px;font-size:11px;padding:1px 5px;margin-left:6px}}
.card p{{margin:8px 0 0;font-size:14px}}
.reason{{color:#666;font-size:12px !important;border-left:2px solid #ddd;padding-left:8px}}
.foot{{color:#888;font-size:12px;margin-top:28px}}
ul{{padding-left:20px}}
table{{border-collapse:collapse;width:100%;font-size:13px;margin-top:8px}}
th,td{{border:1px solid #e5e5e5;padding:6px 8px;text-align:left}}
th{{background:#fafafa}}
td a{{color:#1a5fb4;text-decoration:none}}
@media (prefers-color-scheme:dark){{body{{background:#1b1b1b;color:#e0e0e0}}.card,th,td{{border-color:#3a3a3a}}th{{background:#262626}}.card>a,td a,.nav a,.foot a,.to-top{{color:#7ab0ff}}.to-top{{background:#262626;border-color:#3a3a3a}}.to-top:hover{{background:#303030}}.sub,.meta,.reason,.foot{{color:#9a9a9a}}}}
</style></head><body id="top">
<nav class="nav"><a href="../index.html">← 返回每日精选</a></nav>
<h1>V2EX 每日精选 · {esc(meta['date'])}</h1>
<div class="sub">时间窗 {meta['window']}　候选 {len(all_topics)} 条　AI 评分 {meta['scored']} 条　精选 {len(topics)} 条　API 请求 {meta['calls']} 次（缓存命中 {meta['cache_hits']}）　{esc(nodes)}</div>
{f'<h3>今日看点</h3><ul>{points}</ul>' if points else ''}
{''.join(sections)}
<h3>全部候选（{len(all_topics)}）</h3>
<table><thead><tr><th>标题</th><th>节点</th><th>回复</th><th>评分</th><th>时间</th></tr></thead><tbody>{rows}</tbody></table>
<p class="foot">{esc(SOURCE_NOTE)}<a href="#top">↑ 回到顶部</a></p>
<a class="to-top" href="#top" title="回到顶部" aria-label="回到顶部">↑</a>
</body></html>
"""


def write_index(base_dir: Path) -> Path | None:
    """按日期倒序列出每天的报告，方便回看。"""
    days = sorted((d for d in base_dir.iterdir() if (d / "report.html").is_file()), reverse=True) if base_dir.is_dir() else []
    if not days:
        return None
    items = "".join(
        f'<li><a href="{d.name}/report.html">{d.name}</a>　<a class="sub" href="{d.name}/report.md">Markdown</a></li>' for d in days
    )
    path = base_dir / "index.html"
    path.write_text(
        f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>V2EX 每日精选</title>
<style>body{{font-family:-apple-system,"Segoe UI",sans-serif;max-width:640px;margin:24px auto;padding:0 16px;line-height:1.6}}li{{margin:6px 0}}.sub{{color:#888;font-size:12px}}</style>
</head><body><h2>V2EX 每日精选</h2><ul>{items}</ul><p class="sub">{html.escape(SOURCE_NOTE)}</p></body></html>
""",
        encoding="utf-8",
    )
    return path


# ── CLI ─────────────────────────────────────────────────────────────────────


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="V2EX 每日精选：抓取主题 + AI 打分摘要，产出静态站点")
    parser.add_argument("--day", default=None, help="数据归属日 YYYY-MM-DD（北京时间整天），默认昨天")
    parser.add_argument("--catch-up", type=int, metavar="DAYS", default=0, help="自动补生成最近 DAYS 天内缺失的日报（不含今天），默认关闭")
    parser.add_argument("--hours", type=int, default=None, help="滚动窗口模式的时间窗（小时）；指定后不再按自然日归属")
    parser.add_argument("--top", type=int, default=15, help="最终精选条数，默认 15")
    parser.add_argument("--score-limit", type=int, default=60, help="参与 AI 打分的候选数上限（按热度取），默认 60")
    parser.add_argument("--nodes", default=None, help="只抓这些节点，逗号分隔（默认用内置关注列表）")
    parser.add_argument("--delay", type=float, default=REQUEST_DELAY, help=f"请求间隔秒数，默认 {REQUEST_DELAY}")
    parser.add_argument("--no-ai", action="store_true", help="只抓取与排序，不调用 AI")
    parser.add_argument("--no-cache", action="store_true", help="忽略本地缓存，强制重新请求 API")
    parser.add_argument("--site", default="site", help="公开站点目录，默认 ./site")
    parser.add_argument("--data", default="data", help="本地数据目录（含 topics.json 与缓存），默认 ./data")
    return parser.parse_args()


def generate_report(
    args: argparse.Namespace,
    *,
    nodes: list[str],
    site_dir: Path,
    data_dir: Path,
    since: int,
    until: int,
    report_date: str,
    window: str,
) -> None:
    """生成单个日期（或滚动窗口）的报告与索引。"""
    out_dir = site_dir / report_date
    out_dir.mkdir(parents=True, exist_ok=True)

    client = V2exClient(data_dir / "cache" / report_date, use_cache=not args.no_cache, delay=args.delay)
    print(f"抓取 V2EX（{window}，节点 {len(nodes)} 个）...", flush=True)
    pool = collect(client, since=since, until=until, nodes=nodes)
    ranked = sorted(pool.values(), key=lambda t: (-t.heat, -t.created))
    to_score = ranked[: args.score_limit]
    print(f"候选 {len(ranked)} 条，API 请求 {client.calls} 次（缓存命中 {client.cache_hits}），配额余量 {client.remaining if client.remaining is not None else '—'}", flush=True)

    selected = to_score[: args.top]
    overview: list[str] = []
    scored = 0
    if not args.no_ai and to_score:
        config = ModelConfig.from_env()
        if not config.ready:
            raise SystemExit("缺少模型配置，请设置 MODEL_BASE_URL / MODEL_API_KEY / MODEL_NAME（或加 --no-ai 只抓取）")
        scored = summarize(config, to_score, window=window)
        print(f"AI 打分完成 {scored}/{len(to_score)} 条", flush=True)
        if scored:
            # 有 AI 评分时按价值筛：低于 MIN_SCORE 的只留在「全部候选」里
            picked = sorted((t for t in to_score if t.score >= MIN_SCORE), key=lambda t: (-t.score, -t.heat))[: args.top]
            selected = picked or to_score[: args.top]
            overview = write_overview(config, selected)
    print(f"精选 {len(selected)} 条", flush=True)

    node_counts: dict[str, int] = {}
    for topic in ranked:
        node_counts[topic.node_title] = node_counts.get(topic.node_title, 0) + 1
    top_nodes = dict(sorted(node_counts.items(), key=lambda item: -item[1])[:8])

    meta = {"date": report_date, "window": window, "calls": client.calls, "cache_hits": client.cache_hits, "scored": scored, "node_counts": top_nodes}
    (out_dir / "report.md").write_text(render_markdown(selected, ranked, overview, meta), encoding="utf-8")
    (out_dir / "report.html").write_text(render_html(selected, ranked, overview, meta), encoding="utf-8")
    # topics.json 含帖子正文全文，只写本地数据目录，绝不进公开站点
    (data_dir / "topics.json").write_text(json.dumps([asdict(t) for t in ranked], ensure_ascii=False, indent=2), encoding="utf-8")
    index = write_index(site_dir)

    print(f"报告：{out_dir / 'report.html'}")
    if index:
        print(f"索引：{index}")


def main() -> int:
    args = parse_args()
    load_dotenv()
    nodes = [n.strip() for n in args.nodes.split(",") if n.strip()] if args.nodes else list(NODE_WEIGHTS)
    now_ts = int(time.time())
    now = datetime.fromtimestamp(now_ts, TZ)
    site_dir = Path(args.site)
    data_dir = Path(args.data)

    if args.catch_up:
        if args.day or args.hours is not None:
            raise SystemExit("--catch-up 不能与 --day / --hours 同时使用")
        today = now.date()
        days = [today - timedelta(days=i) for i in range(args.catch_up, 0, -1)]
        missing = [d for d in days if not (site_dir / d.isoformat() / "report.html").is_file()]
        if not missing:
            print(f"最近 {args.catch_up} 天报告已齐全，无需补跑", flush=True)
            return 0
        print(f"待补生成 {len(missing)} 天：{', '.join(d.isoformat() for d in missing)}", flush=True)
        for day in missing:
            since = int(datetime.combine(day, datetime.min.time(), TZ).timestamp())
            generate_report(
                args, nodes=nodes, site_dir=site_dir, data_dir=data_dir,
                since=since, until=since + 86400, report_date=day.isoformat(),
                window=f"{day.isoformat()} 全天（北京时间）",
            )
        return 0

    if args.hours is None:
        # 自然日模式：[目标日 00:00, 次日 00:00)，北京时间无夏令时，整天恒为 86400 秒
        day = date.fromisoformat(args.day) if args.day else (now - timedelta(days=1)).date()
        since = int(datetime.combine(day, datetime.min.time(), TZ).timestamp())
        until = since + 86400
        report_date = day.isoformat()
        window = f"{report_date} 全天（北京时间）"
    else:
        until = now_ts
        since = now_ts - args.hours * 3600
        report_date = now.strftime("%Y-%m-%d")
        window = f"过去 {args.hours} 小时"

    generate_report(
        args, nodes=nodes, site_dir=site_dir, data_dir=data_dir,
        since=since, until=until, report_date=report_date, window=window,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
