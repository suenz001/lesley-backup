---
name: free-deep-search
description: Perform a deep web search using DuckDuckGo, crawl top 3-5 results, and provide a comprehensive summarized report with references.
metadata: {"openclaw":{"emoji":"🔍","requires":{"bins":["python3"]}}}
---

# Free Deep Search 🔍

A custom skill for Lesley to provide high-quality, summarized web information without needing external paid APIs (uses DuckDuckGo).

## Usage

Use this skill when the Master asks for "deep search", "detailed summary of a topic", or latest information from multiple sources.

### 🛠️ Execution Command

```bash
python3 /home/ubuntu/.openclaw/workspace/skills/free-deep-search/scripts/deep_search.py "your search query"
```

## Guidelines for Lesley

1.  **Analyze**: Read the content from multiple sources provided by the script.
2.  **Filter**: Remove redundant information and ads.
3.  **Summarize**: Provide a structured report in **Traditional Chinese**.
4.  **Reference**: Always include the source links at the end of the report.
5.  **Persona**: Keep the tone professional yet warm, as a loyal secretary.
