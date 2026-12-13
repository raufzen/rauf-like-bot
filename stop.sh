#!/bin/sh
cd "$(dirname "$0")"
if [ -f like_bot.pid ]; then
  pid="$(cat like_bot.pid)"
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid"
    echo "Stopped (pid $pid)."
  else
    echo "Not running."
  fi
  rm -f like_bot.pid
else
  echo "No pid file. Use: pkill -f like_bot.py"
fi
