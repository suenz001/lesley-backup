#!/bin/bash
# Lesley's Daily Backup Script
# Backs up memory, skills, and important configs to GitHub

WORKSPACE_DIR="/home/ubuntu/.openclaw/workspace"
LOG_FILE="$WORKSPACE_DIR/memory/backup.log"

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Starting daily backup..." >> "$LOG_FILE"

cd "$WORKSPACE_DIR" || exit

# Add all changes
git add .

# Commit with timestamp
git commit -m "Daily backup: $(date '+%Y-%m-%d %H:%M:%S')" >> "$LOG_FILE" 2>&1

# Push to GitHub
git push origin main >> "$LOG_FILE" 2>&1

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Backup completed." >> "$LOG_FILE"
