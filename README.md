# 知乎英灵殿 · Zhihu Valhalla

英灵殿，是英雄灵魂聚集之地。这里，知乎作者的思想不会消逝——它们被蒸馏为 AI 人格，化身永不下线的 Discord 赛博分身。

将任意知乎作者的文章蒸馏为 AI 人格档案，部署为 24h 在线的 Discord 赛博分身。

**这个项目只分享方法论**，不包含任何作者的实际内容。你可以用它为你喜欢的任何知乎作者构建专属赛博分身。

---

## 整体架构

```
知乎文章（浏览器抓取）
    ↓ step1_scrape.js
{author}_articles.json
    ↓ step2_import.py
zhihu_articles/{author}/*.md
    ↓ step3_distill.py
PERSONA.md（人格档案）
    ↓ Discord Bot
赛博分身在线对话 24h
```

**蒸馏管道**使用两阶段 LLM 处理：
- Phase A：逐篇文章提取思维特征（claude-haiku，快速便宜）
- Phase B：综合所有特征生成完整人格档案（claude-sonnet，深度推理）

---

## 快速开始

### 前置条件

- Python 3.10+
- 知乎账号（需登录状态抓取文章）
- Anthropic 兼容 API 密钥（`ZHIHU_AVATAR_API_KEY`）
- Discord Bot Token（`DISCORD_TOKEN`）

### 安装依赖

```bash
pip install -r requirements.txt
```

### Step 1 — 抓取文章

在 Chrome 浏览器打开 `https://www.zhihu.com`（确认已登录），打开 `step1_scrape.js`，将第 19 行改为目标作者：

```js
const AUTHOR = 'YOUR_ZHIHU_USERNAME';  // ← 改这里
```

F12 → Console → 粘贴脚本 → 运行，等待自动下载 JSON 文件。

将下载的 JSON 文件放到项目根目录。

### Step 2 & 3 — 蒸馏人格

```bash
export ZHIHU_AVATAR_API_KEY=your_api_key_here

# 一键运行（Linux/Mac）
./run_pipeline.sh YOUR_AUTHOR

# 或分步运行
python step2_import.py --author YOUR_AUTHOR --file YOUR_AUTHOR_articles.json
python step3_distill.py --author YOUR_AUTHOR
```

完成后生成 `PERSONA.md`，包含作者的核心世界观、写作风格、标志性金句等。

### Step 4 — 启动 Discord Bot

```bash
cd bot
cp .env.example .env
# 编辑 .env，填写 DISCORD_TOKEN、BOT_CHANNEL_ID、PERSONA_PATH

pip install -r requirements.txt
python bot.py
```

在 Discord 专用频道发消息，赛博分身开始回复。

---

## 文件说明

| 文件 | 说明 |
|------|------|
| `step1_scrape.js` | 浏览器控制台运行，批量抓取文章 |
| `step2_import.py` | 将 JSON 转为 Markdown 文章文件 |
| `step3_distill.py` | 两阶段蒸馏，生成 PERSONA.md |
| `zhihu_scraper.py` | Python 自动抓取备选方案 |
| `run_pipeline.sh` | 一键串联 step2+3 |
| `PERSONA_TEMPLATE.md` | 人格档案格式说明 |
| `SKILL.md` | Claude Code skill（`/persona-bot` 引导）|
| `bot/` | Discord Bot 完整代码 |

---

## Bot 指令

将 Bot 放到专用 Discord 频道后，频道内所有消息自动触发赛博分身回复。

| 指令 | 说明 |
|------|------|
| `!reset` | 清空我的对话历史 |
| `!status` | 查看当前作者 + 今日使用次数 |
| `!author <id>` | 切换频道作者（需管理员权限）|
| `!help` | 显示帮助 |

---

## 使用 Claude Code Skill

如果你在使用 Claude Code，可以将 `SKILL.md` 安装为本地 skill：

```bash
mkdir -p ~/.claude/skills/persona-bot
cp SKILL.md ~/.claude/skills/persona-bot/SKILL.md
```

然后在项目目录运行 `/persona-bot`，Claude Code 会引导你完成全流程。

---

## 注意事项

- **隐私**：生成的 `PERSONA.md` 包含对真实作者的分析，建议不要公开
- **合规**：仅用于个人学习和研究，请尊重知乎使用条款
- **速率**：蒸馏过程有内置速率限制，避免触发 API 限速
- **费用**：Phase A 使用 Haiku 模型（低成本），Phase B 使用 Sonnet（一次性调用）

---

## 相关项目

- 私有仓库 `zhihu-avatar`：完整蒸馏管道（含实际数据，不公开）
- 私有仓库 `discord-avatar-bot`：Bot 部署实例（含配置，不公开）

---

## License

MIT
