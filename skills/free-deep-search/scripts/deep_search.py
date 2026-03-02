import sys
import json
import subprocess
import trafilatura
import time
import re

# Path to the existing search script
SEARCH_SCRIPT = "/home/ubuntu/.openclaw/workspace/skills/web-search/scripts/search.py"

def deep_search(query, max_results=3):
    results = []
    # If the query contains Chinese, we might want to search in English too, 
    # but for now let's just make sure the script handles the query correctly.
    print(f"🔍 Deep searching (via News channel) for: {query}...", file=sys.stderr)
    
    # 1. Use existing web-search skill with News type
    cmd = ["python3", SEARCH_SCRIPT, query, "--type", "news", "--max-results", str(max_results), "--format", "json"]
    try:
        # Ensure correct encoding for Chinese characters in subprocess
        process = subprocess.run(cmd, capture_output=True, text=True, check=True)
        output = process.stdout
        
        # Find JSON array in the output
        json_match = re.search(r'\[\s*\{.*\}\s*\]', output, re.DOTALL)
        if json_match:
            search_results = json.loads(json_match.group(0))
        else:
            print("❌ No news results found in the structured output.", file=sys.stderr)
            return []
    except Exception as e:
        print(f"❌ Search Script Error: {e}", file=sys.stderr)
        return []

    # 2. Iterate and crawl each URL
    for r in search_results:
        url = r.get('href') or r.get('url')
        title = r.get('title')
        if not url: continue
        
        print(f"📄 Fetching: {url}", file=sys.stderr)
        try:
            # Use trafilatura for extraction
            downloaded = trafilatura.fetch_url(url)
            if downloaded:
                content = trafilatura.extract(downloaded)
                if content:
                    results.append({
                        "title": title,
                        "url": url,
                        "content": content[:3000]
                    })
                    print(f"✅ Successfully extracted from {title}", file=sys.stderr)
                else:
                    # Fallback to the snippet from search if crawl fails
                    results.append({
                        "title": title,
                        "url": url,
                        "content": r.get('body', 'No content could be extracted.')
                    })
            time.sleep(1)
        except Exception as fe:
            print(f"⚠️ Fetch Error: {fe}", file=sys.stderr)
            
    return results

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(1)
    
    user_query = sys.argv[1]
    search_data = deep_search(user_query)
    print(json.dumps(search_data, ensure_ascii=False, indent=2))
