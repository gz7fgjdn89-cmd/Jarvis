# Ollama (one-time install for screen vision)

Jarvis auto-starts Ollama and ensures a VL model when you ask **what's on screen?** / **describe**. You only install Ollama once — you do not need to open the Ollama app every time.

## Install once (Windows · RX 5700)

1. Download and install **Ollama for Windows** from [https://ollama.com/download](https://ollama.com/download).
2. Finish the installer (it adds `ollama` to PATH and may start the tray app once).
3. Optional first pull (Jarvis will pull on first describe if you skip this):

```powershell
ollama pull qwen3-vl:4b
# If VRAM is tight (~8 GB), prefer:
# ollama pull qwen2.5vl:3b
# or: ollama pull qwen3-vl:2b
```

4. You can quit the Ollama window afterward. On the next HUD describe, Jarvis:
   - probes `http://127.0.0.1:11434`
   - starts `ollama serve` (or the Ollama app) if needed — chip **Starting Ollama…**
   - pulls a missing model — chip **Pulling model…**
   - runs vision — chip **Analyzing…**

## Config

`configs/routing.yaml` → `local:`

| Key | Default | Meaning |
|-----|---------|---------|
| `ollama_host` | `http://127.0.0.1:11434` | API base |
| `ollama_autostart` | `true` | Start serve/app when host is down |
| `ollama_auto_pull` | `true` | Pull VL model if not installed |
| `vlm_model` | `qwen3-vl:4b` | Preferred model |
| `vlm_model_fallbacks` | `qwen2.5vl:3b`, … | Tried / pulled after preferred |
| `ollama_start_timeout_sec` | `60` | Wait for API after start |
| `ollama_pull_timeout_sec` | `600` | Pull timeout (large downloads) |

HUD screen-asks still upgrade `provider: stub` → `auto` for that turn so day-to-day describe uses this path without editing YAML.

## AMD / Vulkan note

This host is **AMD RX 5700** — use Ollama’s **Vulkan** build (current Windows installer). Do not expect CUDA/NVIDIA NIM.

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| Chip stuck on Starting Ollama… | Reinstall Ollama; confirm `ollama serve` works in PowerShell |
| Pulling model… forever | Check disk/network; try a smaller tag (`qwen3-vl:2b`) |
| Honest “no local VLM” reply | Install Ollama (this doc); or run llama.cpp at `:8080` |
| Want manual control only | Set `ollama_autostart: false` / `ollama_auto_pull: false` |
