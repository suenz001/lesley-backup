#!/usr/bin/env python3
"""
Horizon 放贷数据提取脚本
用于每日综合报告
"""
import re
import os

LOG_FILE = "/home/ubuntu/.openclaw/workspace/horizon/horizon_active.log"

def get_horizon_status():
    """从日志檔抓取最新的放贷数据"""
    if not os.path.exists(LOG_FILE):
        return None
    
    try:
        with open(LOG_FILE, 'r') as f:
            lines = f.readlines()
        
        # 找到最后一行包含 💰 的记录
        for line in reversed(lines):
            if "💰 available=" in line:
                # 解析数据
                match = re.search(r'available=([\d.]+),\s*active_loans=([\d.]+),\s*equity=([\d.]+)', line)
                if match:
                    return {
                        'available': float(match.group(1)),
                        'active_loans': float(match.group(2)),
                        'equity': float(match.group(3))
                    }
        return None
    except Exception as e:
        print(f"Error: {e}")
        return None

def format_report():
    """格式化报告区块"""
    data = get_horizon_status()
    if not data:
        return "📊 **Bitfinex 放贷状况**：无法获取数据"
    
    return f"""📊 **Bitfinex 放贷状况**
• 可用资金：{data['available']:.2f} USD
• 活跃放贷：{data['active_loans']:.2f} USD
• 总权益：{data['equity']:.2f} USD"""

if __name__ == "__main__":
    print(format_report())
