#!/bin/bash
# Horizon V35 守護進程 (Lesley Watchdog)
WORKSPACE="/home/ubuntu/.openclaw/workspace/horizon_trader"
SCRIPT="horizon_v35.py"
LOG="/home/ubuntu/.openclaw/workspace/horizon_trader/guardian.log"

cd $WORKSPACE

if ps aux | grep -v grep | grep "$SCRIPT" > /dev/null
then
    echo "[$(date)] Horizon V35 is running." >> $LOG
else
    echo "[$(date)] Horizon V35 is NOT running. Restarting..." >> $LOG
    nohup python3 -u "$SCRIPT" >> horizon_active.log 2>&1 &
fi
