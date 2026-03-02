import subprocess
import json
import sys
import os
import warnings

# 忽略 deprecation warning
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", message=".*duckduckgo_search.*")

# 使用 web-search 技能中的 search.py
SEARCH_SCRIPT = "/home/ubuntu/.openclaw/workspace/skills/web-search/scripts/search.py"

def fetch_crypto_news(query="crypto market news", max_results=5):
    # 確保 query 不為空
    if not query or not query.strip():
        query = "crypto market news"
    
    try:
        cmd = [
            "python3", SEARCH_SCRIPT,
            query,
            "--type", "news",
            "--time-range", "d",
            "--max-results", str(max_results),
            "--format", "json"
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        
        # 檢查是否有錯誤輸出
        if result.stderr and "Error" in result.stderr:
            print(f"Search error: {result.stderr}", file=sys.stderr)
        
        if result.returncode == 0:
            # 找到 JSON 部分 (search.py 可能會輸出一些偵錯文字)
            output = result.stdout
            json_start = output.find("[")
            json_end = output.rfind("]") + 1
            if json_start != -1 and json_end != -1:
                data = json.loads(output[json_start:json_end])
                if data and len(data) > 0:
                    return data
        
        # 如果沒有結果，嘗試備用查詢
        if query != "crypto market news":
            return fetch_crypto_news("crypto market news", max_results)
        
        return None
    except subprocess.TimeoutExpired:
        print("Error: Search timeout", file=sys.stderr)
        return None
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return None

if __name__ == "__main__":
    query = sys.argv[1] if len(sys.argv) > 1 else "crypto market news"
    news = fetch_crypto_news(query)
    if news:
        print(json.dumps(news, indent=2, ensure_ascii=False))
    else:
        print("No news found.")
