# fairing

> English：[README.md](README.md)

**ruoyi_talk** · v1.0.0 · MIT

Fairing 把家庭藏书、漫画和文章合在一个网页里。登录后先看今天的推荐，也能从上次停下的地方继续。阅读进度和反馈存在家里的服务器上。原资讯采集、历史索引和 Payload 队列保留。

[阅读网页的使用、数据和运维说明](docs/READING_zh.md)

---

## 文档

| 文档 | 说明 |
|------|------|
| [docs/TRAINING.md](docs/TRAINING.md) | ML 流水线：嵌入、逻辑回归、衰减权重 |
| [docs/SOURCES_AND_RECOMMENDATION_zh.md](docs/SOURCES_AND_RECOMMENDATION_zh.md) | 来源分级、首页推荐规则和验证口径 |
| [docs/LABELING.md](docs/LABELING.md) | 三层打标体系：`\rate`、`\rate --ext`、`\lb` |
| [docs/BACKUP.md](docs/BACKUP.md) | 备份与恢复参考手册 |
| [docs/PAYLOAD.md](docs/PAYLOAD.md) | Payload 队列集成：`\ps`、`\sd`、`\pd` |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | 完整运维手册：所有命令与故障排查 |
| [docs/FREE_READER_PILOT.md](docs/FREE_READER_PILOT.md) | Miniflux/FreshRSS 本地免费试点与公开 AI 源对照 |

---

## 快速开始

### 1. 克隆并安装

```bash
git clone https://github.com/JiekerTime/fairing.git
cd fairing
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 配置 `.env`

```bash
# 本地输出目录；免费试点无需 SMTP 或模型 API key
NEWS_DIR=~/Documents/fairing-news
DATA_DIR=~/Documents/fairing-data

# run 行为默认值
# RUN_CHINESE=false
# RUN_NO_MAIL=true
# RUN_MD=true
# RUN_NOTEBOOK=true
# MAIL_SPLIT_N=2
```

### 3. 配置订阅源

```bash
cp config/sources.local.yaml.example config/sources.local.yaml
# 在 sources.local.yaml 中添加私有订阅源
```

### 4. 启动

```bash
python main.py
```

进入 Shell 后：`\r` 运行首次日报。`\rate` 是可选的文章标注，不再阻断下一次日报。

如需其他阅读器，可导出 14 个公开订阅，导入自托管 Miniflux 或 FreshRSS。导出程序不会读取 `sources.local.yaml` 中的私有源。

```bash
python -m fairing.opml --output /tmp/fairing-reading.opml
```

非交互式 / cron 用法：

```bash
python main.py run [--chinese] [--no-mail] [--no-md] [--no-notebook]
```

---

## Shell 命令速查表

| 快捷键 | 命令 | 参数 | 说明 |
|--------|------|------|------|
| `\r` | `run` | `[--no-mail] [--chinese]` | 完整流水线：RSS → 嵌入 → 评分 → 写摘要 → 发邮件 → 备份 |
| `\rate` | `rate` | `[--ext]` | 可选文章标注；`--ext` 扩展至所有未标文章 |
| `\lb` | `label_browser` | `[关键词]` | 按关键词搜索并修改历史标注 |
| `\ms` | `model_status` | | 分类器状态、训练历史、信号词 |
| `\slr` | `suspect` | | 审查可疑标注（模型与判断分歧 >60%） |
| `\re` | `resend` | | 重建今日文章列表并强制重发邮件 |
| `\dl` | `remd` | | 重建摘要文件，不发邮件 |
| `\t` | `toggle` | `<N>` | 按编号启用或禁用 RSS 订阅源 |
| `\c` | `config` | | 订阅源 · 7 天文章数 · 标注质量 · 上次时间 |
| `\e` | `env` | `[set KEY VALUE]` | 查看或修改 `.env` 变量 |
| `\l` | `log` | | 运行历史及每源文章数 |
| `\bk` | `backup` | | 手动触发备份 |
| `\rs` | `restore` | | 从备份恢复（展示差异，确认后执行） |
| `\pd` | `payload_queue` | `[clear]` | 查看或清空 payload 队列 |
| `\ps` | `payload_search` | `[关键词]` | 浏览全部文章或按关键词过滤；加入 payload 队列 |
| `\sd` | `send_by_id` | `<article_id>` | 按 ID 将指定文章加入 payload 队列 |
| `\fb` | `fb` | `<article_id>` | 标注指定文章（+ 有价值 / - 不感兴趣） |
| `\li` | `list_index` | | 查看 title_index.jsonl 最近条目 |
| `\?` `\h` | `shortcuts` | | 显示命令速查表 |
| `\q` | `quit` | | 退出 |

---

## 打标按键

| 按键 | 操作 |
|------|------|
| `+` | 标记为感兴趣 |
| `-` | 标记为不感兴趣 |
| `n` | 跳过（不记录标注） |
| `o` | 在浏览器中打开链接 |
| `r` | 详读（抓取全文，在 `$EDITOR` 中打开） |
| `d` | 加入 payload 队列 |
| `p` | 返回上一篇 |
| `s` | 保存进度并退出 |

---

## 多端同步

将 `DATA_DIR` 设为云同步目录（OneDrive、iCloud Drive、Dropbox）：

```bash
DATA_DIR=~/OneDrive/fairing
```

所有运行时数据文件（包括 `feedback.jsonl`、`scoring_store.jsonl` 和已训练模型）均写入 `DATA_DIR`。两台设备的典型工作流：

1. **设备 A** 运行 `\r` 和 `\rate`，数据同步到云端。
2. **设备 B** 运行 `\dl`，从同步数据重建本地文件，不拉取 RSS，不发邮件。
3. 任意设备均可运行 `\rate`——`feedback.jsonl` 同步后两端共享同一个模型。

`BACKUP_DIR` 是独立的本地路径；如需跨设备备份，可将其设为云同步路径。

---

## 配置参考

### 核心 `.env` 变量

| 变量 | 是否必填 | 默认值 | 说明 |
|------|----------|--------|------|
| `SMTP_USER` | 仅邮件模式 | — | 163 发件地址 |
| `SMTP_PASSWORD` | 仅邮件模式 | — | 163 授权码 |
| `MAIL_TO` | 仅邮件模式 | — | 收件地址 |
| `LLM_GATEWAY_URL` | 否 | `http://127.0.0.1:8525` | 中文翻译使用的本地 Gateway 地址 |
| `LLM_GATEWAY_API_KEY` | 中文翻译 | — | Fairing 专用客户端密钥，不是 DeepSeek 密钥 |
| `DATA_DIR` | 否 | 项目根目录 | 所有运行时数据文件 |
| `BACKUP_DIR` | 否 | `~/Documents/fairing/data_bak` | 备份目标目录 |
| `NEWS_DIR` | 否 | `~/Documents/fairing-news` | 输出根目录；日摘 → `NEWS_DIR/YYYY-WXX/`；NotebookLM → `NEWS_DIR/notebooklm/` |
| `SEARCH_GATEWAY_URL` / `SG_URL` | 否 | — | 已配置源的全文抓取优先网关 |
| `SEARCH_GATEWAY_API_KEY` | 否 | — | Search Gateway 需要认证时使用 |
| `TRANSLATOR` | 否 | `gateway` | 通过 LLM Gateway 翻译公开资讯 |
| `MAIL_SPLIT_N` | 否 | （关闭） | 将摘要邮件拆分为 N 封 |
| `TOP_N` | 否 | `20` | 邮件中全文展示的文章数 |
| `RUN_MD` | 否 | `true` | 永久禁用 Obsidian 输出：设为 `false` |
| `RUN_NOTEBOOK` | 否 | `true` | 永久禁用 NotebookLM 输出：设为 `false` |
| `RUN_CHINESE` | 否 | `false` | 另写中文日摘；发邮件时也使用中文 |
| `RUN_NO_MAIL` | 否 | `false` | 永不发邮件：设为 `true` |

日摘最多选 20 篇，优先 AI 来源，并避免被单一订阅源占满；其余文章仍留在本地标题索引，可在网页搜索。定时任务运行镜像中的 `/app/main.py`，读取挂载的私有源配置。如果英文稿已写入而中文稿因中断缺失，可执行 `python -m fairing.recover_chinese_note` 从当天本地英文稿恢复；这个命令不发邮件，也不改去重记录。

### sources.yaml 字段说明

| 字段 | 默认值 | 说明 |
|------|--------|------|
| `name` | — | 输出文件和打标界面中的显示名称 |
| `url` | — | RSS/Atom 订阅地址 |
| `category` | `General` | Obsidian 笔记和邮件的分组依据 |
| `tags` | `[]` | subscriber fan-out 使用的语义标签 |
| `firecrawl_fulltext` | `false` | 历史字段名：嵌入前经 Search Gateway 补全文，失败后使用本地 HTTP；托管抓取已禁用 |

回溯窗口现为动态计算（详见 [OPERATIONS.md](docs/OPERATIONS.md)——动态回溯窗口），不再使用每源 `lookback_hours` 字段。

私有订阅填入 `config/sources.local.yaml`（已 gitignore），参照 `config/sources.local.yaml.example` 创建。

---

## License

MIT © [JiekerTime (若呓)](mailto:zhangjunjie@apache.org)

GitHub: https://github.com/JiekerTime/fairing
