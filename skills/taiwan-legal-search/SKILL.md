---
name: taiwan-legal-searcher
description: Search the official "Laws & Regulations Database of The Republic of China" (全國法規資料庫). Use when the user needs to check legal articles, historical amendments, or verify compliance for government gazette audits. Trigger when the user asks for a specific law or "check Article X of Law Y".
---

# Taiwan Legal Searcher

This skill helps in verifying legal references and conducting legal research within the Taiwan jurisdiction.

## Usage Guide

### 1. Site-Specific Search
Use `web-search` with the `site:law.moj.gov.tw` operator to find precise articles.

**Example Query:** `site:law.moj.gov.tw 行政院公報管理及考核作業要點`

### 2. Verify Article Content
When checking a specific article, search for the full text to ensure accuracy.

## Guidelines for Lesley
- Always cite the specific Law Name and Article Number.
- If checking "current" vs "past" versions, search for "修正條文" or "歷次沿革".
- Ensure the terminology matches the "審查最高指導原則彙編".
