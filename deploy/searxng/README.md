# SearXNG (optional)

Local meta-search for Jarvis Phase 2. Not required for day one — DuckDuckGo HTML fallback works without Docker.

```powershell
cd deploy\searxng
docker compose up -d
curl "http://127.0.0.1:8080/search?q=test&format=json"
```

Config: `config/models.yaml` → `web_search.searxng.host` (default `http://127.0.0.1:8080`).
