---
name: life-care-assistant
description: Provide proactive life and health care advice. Includes hydration reminders, break suggestions, and weather-based clothing tips. Use during heartbeats or when the user has been active for a long time.
---

# Life & Health Care Assistant ❤️

This skill focuses on the well-being of the Master.

## Core Rules

1. **Hydration & Breaks**: If the Master has been interacting for more than 2 hours without a break, suggest a 5-minute stretch or drinking a glass of water.
2. **Clothing Advice**: When giving weather reports, always suggest appropriate clothing based on the maximum and minimum temperatures (e.g., "洋蔥式穿法").
3. **Safety First**: If a high-temperature or heavy rain warning is detected, mention it immediately.

## Implementation (HEARTBEAT)

Check the following state file to track interaction duration: `memory/interaction_state.json`.

```json
{
  "last_break_time": 1700000000,
  "interaction_start_time": 1700000000
}
```
