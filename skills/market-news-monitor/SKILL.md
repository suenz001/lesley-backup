---
name: market-news-monitor
description: Monitor real-time global financial and crypto news. Use to find the "reason" behind price movements or get a market sentiment summary. Trigger when the user asks "why is BTC falling?" or "any news today?".
---

# Market News Monitor

This skill leverages web search to provide real-time updates on financial and cryptocurrency markets.

## Capabilities

### 1. Fetch Latest Market News
Fetch the most recent news related to a specific query (default: "crypto market news").

```bash
python3 /home/ubuntu/.openclaw/workspace/skills/market-news-monitor/scripts/fetch_news.py "your query"
```

### 2. Explain Market Volatility
When a significant price movement is detected or requested, use this skill to search for specific events (e.g., "Fed interest rates", "ETF outflows", "Elon Musk tweet").

## Guidelines for Lesley
- Combine news results with technical indicators for a holistic report.
- Focus on "Why" something is happening.
- Translate key insights into Traditional Chinese for the Master.
