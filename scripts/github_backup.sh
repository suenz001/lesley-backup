#!/bin/bash
# Lesley's Backup Script
# Purpose: Backup memory, skills, and configuration to GitHub

WORKSPACE_DIR="/home/ubuntu/.openclaw/workspace"
LOG_FILE="$WORKSPACE_DIR/memory/backup.log"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting backup to GitHub..." >> "$LOG_FILE"

cd "$WORKSPACE_DIR" || exit

# Add all changes (memory files, skills, configs)
git add .

# Commit with timestamp
git commit -m "Scheduled Backup: $(date '+%Y-%m-%d %H:%M:%S')"

# Push to GitHub
git push origin master >> "$LOG_FILE" 2>&1

if [ $? -eq 0 ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Backup successful!" >> "$LOG_FILE"
else
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Backup FAILED. Check network or credentials." >> "$LOG_FILE"
fi
