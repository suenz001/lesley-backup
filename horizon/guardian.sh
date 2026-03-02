#!/bin/bash
# Horizon 守護進程 (Lesley Watchdog)
WORKSPACE="/home/ubuntu/.openclaw/workspace/horizon"
SCRIPT="horizon_lender.py"
LOG="/home/ubuntu/.openclaw/workspace/horizon/guardian.log"

cd $WORKSPACE

if ps aux | grep -v grep | grep "$SCRIPT" > /dev/null
then
    echo "[$(date)] Horizon is running." >> $LOG
else
    echo "[$(date)] Horizon is NOT running. Restarting..." >> $LOG
    # 確保環境變數路徑正確，直接執行
    nohup python3 -u "$SCRIPT" >> horizon_active.log 2>&1 &
fi
