#!/bin/bash
# 构建并运行招投标采集器 Docker 容器
# 用法: ./run.sh [--debug] [--platform yangzhou_zfcg]

set -e

cd "$(dirname "$0")"

IMAGE="bidding-monitor"
CONTAINER="bidding-monitor-$(date +%s)"

echo "📦 构建 Docker 镜像..."
docker build -t "$IMAGE" .

echo ""
echo "🚀 启动容器（--network host 共享宿主机网络，代理 127.0.0.1:7897 直接可用）..."
echo ""

# 代理配置
# 政府网站 *.gov.cn 直连，其他走宿主机代理
PROXY_SERVER="http://127.0.0.1:7897"
PROXY_BYPASS="*.gov.cn, localhost, 127.0.0.1, 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, ::1"

docker run --rm \
    --network host \
    -v "$(pwd):/app" \
    -e HTTP_PROXY="$PROXY_SERVER" \
    -e HTTPS_PROXY="$PROXY_SERVER" \
    -e NO_PROXY="$PROXY_BYPASS" \
    -e http_proxy="$PROXY_SERVER" \
    -e https_proxy="$PROXY_SERVER" \
    -e no_proxy="$PROXY_BYPASS" \
    "$IMAGE" \
    python3 scraper.py "$@"
