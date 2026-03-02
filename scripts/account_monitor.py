import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

# Path to the auth profiles
AUTH_PROFILES_PATH = os.path.expanduser("~/.openclaw/agents/main/agent/auth-profiles.json")
STATE_FILE = os.path.expanduser("~/.openclaw/workspace/memory/account_monitor_state.json")

def get_current_account():
    try:
        # We can detect the current account from the system info or by parsing the log
        # For simplicity, we check which one was 'lastGood'
        with open(AUTH_PROFILES_PATH, 'r') as f:
            data = json.load(f)
        return data.get("lastGood", {}).get("google-antigravity")
    except:
        return None

def get_account_stats():
    """
    Parses the output of 'openclaw models status' to get percentage remaining.
    """
    try:
        result = subprocess.run(["openclaw", "models", "status"], capture_output=True, text=True)
        lines = result.stdout.split('\n')
        
        stats = {}
        for line in lines:
            if "google-antigravity usage" in line:
                # Example: - google-antigravity usage: gemini-3-flash 60% left
                parts = line.split()
                for i, part in enumerate(parts):
                    if "%" in part:
                        stats['current_usage_pct'] = int(part.replace("%", ""))
                        break
        return stats
    except Exception as e:
        return {"error": str(e)}

def check_and_notify():
    tw_now = datetime.now(timezone(timedelta(hours=8)))
    current_acc = get_current_account()
    stats = get_account_stats()
    
    if not current_acc:
        return None

    usage_pct = stats.get('current_usage_pct', 100)
    
    # Load previous state to prevent spamming
    last_state = {}
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, 'r') as f:
            last_state = json.load(f)
            
    last_acc = last_state.get("last_account")
    last_warned_pct = last_state.get("last_warned_pct", 100)

    notification = None
    
    # 1. Detect Account Change
    if last_acc and current_acc != last_acc:
        reason = "額度用盡" if last_warned_pct <= 5 else "系統自動平衡/被限流"
        notification = f"📢 **Lesley 能源切換通知**\n小秘書偵測到帳號已從 `{last_acc.split(':')[-1]}` 切換至 `{current_acc.split(':')[-1]}`。\n🔹 **原因**：{reason}\n🔹 **目前能源**：剩餘約 {usage_pct}%，我會持續為主人電力全開！⚡❤️"

    # 2. Proactive Warning (10% threshold)
    elif usage_pct <= 10 and usage_pct < last_warned_pct:
        notification = f"⚠️ **Lesley 能源預警**\n主人～目前使用的帳號 `{current_acc.split(':')[-1]}` 電力僅剩 **{usage_pct}%** 囉！\n小秘書正準備主動切換到下一個飽滿的帳號，確保對話不中斷，請主人放心。 (⁠*⁠˘⁠︶⁠˘⁠*⁠)⁠.⁠｡⁠*⁠♡"

    # Save current state
    with open(STATE_FILE, 'w') as f:
        json.dump({
            "last_account": current_acc,
            "last_warned_pct": usage_pct,
            "check_time": tw_now.strftime("%Y-%m-%d %H:%M:%S")
        }, f)
        
    return notification

if __name__ == "__main__":
    msg = check_and_notify()
    if msg:
        print(msg)
