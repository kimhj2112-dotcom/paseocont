#!/usr/bin/env bash
# paseocont 켜기 (리눅스) → http://127.0.0.1:8850 , 폰은 https://<PC>.<tailnet>.ts.net:8850
cd "$(dirname "$0")" && exec python3 server.py "$@"
