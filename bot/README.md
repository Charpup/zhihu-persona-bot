# 知乎赛博分身 Discord Bot

将知乎作者人格档案（PERSONA.md）部署为 24h 在线的 Discord Bot。

---

## 云端 VM 接力部署步骤

### 前置条件

- Python 3.10+
- git + GitHub 账户访问权限（`gh auth login` 已完成）
- Discord Bot Token（见下方注册步骤）

### 1. 克隆两个仓库

```bash
git clone https://github.com/Charpup/zhihu-avatar
git clone https://github.com/Charpup/discord-avatar-bot
```

### 2. 安装依赖

```bash
cd discord-avatar-bot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. 配置环境变量

```bash
cp .env.example .env
nano .env  # 或用任意编辑器
```

填入以下字段：

| 变量 | 说明 |
|------|------|
| `DISCORD_TOKEN` | Discord Bot Token |
| `ZHIHU_AVATAR_API_KEY` | Anthropic 兼容 API 密钥 |
| `BOT_CHANNEL_ID` | 专用 Discord 频道 ID |
| `PERSONA_PATH` | 指向 `../zhihu-avatar/PERSONA.md` 的绝对路径 |

PERSONA_PATH 示例（根据实际克隆路径调整）：
```
PERSONA_PATH=/home/ubuntu/zhihu-avatar/PERSONA.md
```

### 4. 启动测试

```bash
source .venv/bin/activate
python bot.py
```

看到 `Bot 上线：xxx` 日志即成功。在 Discord 专用频道发一条消息验证回复。

### 5. systemd 守护进程（生产用）

创建服务文件（路径按实际调整）：

```bash
sudo nano /etc/systemd/system/discord-avatar-bot.service
```

内容：

```ini
[Unit]
Description=知乎赛博分身 Discord Bot
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/discord-avatar-bot
ExecStart=/home/ubuntu/discord-avatar-bot/.venv/bin/python bot.py
Restart=on-failure
RestartSec=10
EnvironmentFile=/home/ubuntu/discord-avatar-bot/.env

[Install]
WantedBy=multi-user.target
```

启用并启动：

```bash
sudo systemctl daemon-reload
sudo systemctl enable discord-avatar-bot
sudo systemctl start discord-avatar-bot
sudo systemctl status discord-avatar-bot
```

查看日志：

```bash
journalctl -u discord-avatar-bot -f
```

---

## Discord Bot 注册（如尚未完成）

1. 访问 https://discord.com/developers/applications
2. New Application → 命名（如 `知乎赛博分身`）
3. Bot → Add Bot → 复制 Token（存为 `DISCORD_TOKEN`）
4. Bot → 开启 `Message Content Intent`
5. OAuth2 → URL Generator → 勾选 `bot` → 权限：`Send Messages` + `Read Message History` + `Read Messages/View Channels`
6. 生成邀请链接 → 邀请到你的 Discord 服务器
7. 右键专用频道 → 复制频道 ID（需在 Discord 设置 → 高级 → 开启开发者模式）

---

## Bot 指令

在专用频道（`BOT_CHANNEL_ID`）直接发消息即可与赛博分身对话。

| 指令 | 说明 |
|------|------|
| `!reset` | 清空我的对话历史 |
| `!status` | 查看当前作者 + 今日使用次数 |
| `!author <id>` | 切换频道作者（需管理员权限） |
| `!help` | 显示帮助 |

---

## 验证清单

- [ ] Bot 在线，日志显示 `Bot 上线`
- [ ] 在专用频道发消息 → Bot 以人格回复
- [ ] 连续 3 条消息 → 保持多轮对话上下文
- [ ] `!reset` → 确认清空，下一轮无记忆
- [ ] `!status` → 显示作者 + 今日次数
- [ ] 发超过 DAILY_LIMIT 条 → Bot 提示已达上限
