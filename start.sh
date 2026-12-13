#!/bin/sh
set -e
cd "$(dirname "$0")"
if [ -f like_bot.pid ] && kill -0 "$(cat like_bot.pid)" 2>/dev/null; then
  echo "Already running (pid $(cat like_bot.pid))."
  exit 0
fi
nohup python -u like_bot.py "$@" >> like_bot.log 2>&1 &
echo $! > like_bot.pid
echo "RAUFZEN LIKE BOT started (pid $(cat like_bot.pid)). Log: like_bot.log"
