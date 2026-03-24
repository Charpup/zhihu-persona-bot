#!/bin/bash
# run_pipeline.sh — 知乎赛博分身一键运行脚本
#
# 用法：
#   ./run_pipeline.sh <author> <json_file>
#   ./run_pipeline.sh someone someone_articles.json
#
# 前置条件：
#   1. 已完成浏览器 step1_scrape.js 抓取，JSON 文件放在本目录
#   2. 设置环境变量 ZHIHU_AVATAR_API_KEY

set -e  # 任一步骤出错即停止

AUTHOR="${1}"
JSON_FILE="${2:-${AUTHOR}_articles.json}"

if [ -z "$AUTHOR" ]; then
    echo "[ERR] 请提供作者名参数"
    echo "用法: ./run_pipeline.sh <author> [json_file]"
    exit 1
fi

echo "=== 知乎赛博分身管道 ==="
echo "  作者: $AUTHOR"
echo "  JSON: $JSON_FILE"
echo ""

# 检查 JSON 文件是否存在
if [ ! -f "$JSON_FILE" ]; then
    echo "[ERR] JSON 文件不存在: $JSON_FILE"
    echo "  请先运行浏览器端 step1_scrape.js 脚本并将结果文件放到本目录"
    exit 1
fi

# 检查 API Key
if [ -z "$ZHIHU_AVATAR_API_KEY" ]; then
    echo "[ERR] 未设置 ZHIHU_AVATAR_API_KEY"
    echo "  请运行: export ZHIHU_AVATAR_API_KEY=your_key"
    exit 1
fi

# Step 1: 导入文章
echo "[1/2] 导入文章..."
python step2_import.py --author "$AUTHOR" --file "$JSON_FILE"

echo ""

# Step 2: 蒸馏人格
echo "[2/2] 蒸馏人格（Phase A Haiku + Phase B Sonnet）..."
python step3_distill.py --author "$AUTHOR"

echo ""
echo "✅ 管道完成！"
echo ""
echo "下一步，配置 Discord Bot："
echo "  cd bot && cp .env.example .env"
echo "  # 填写 DISCORD_TOKEN, PERSONA_PATH 等"
echo "  python bot.py"
