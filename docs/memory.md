# Lasting local memory

Jarvis keeps a small set of **durable facts** on this PC so later turns can use them. It does **not** save full chat transcripts.

## What is stored

- User preferences (`I prefer brief replies`)
- Names (`My name is Ferdinand`)
- Decisions (`We decided to stay local-first`)
- Standing instructions (`Always answer in British English`)
- Explicit `remember that …` facts

Secrets, API keys, passwords, and tokens are **refused**.

## Where the file lives

| Host | Path |
|------|------|
| **Windows** | `%LOCALAPPDATA%\Jarvis\memory.json` — typically `C:\Users\<you>\AppData\Local\Jarvis\memory.json` |
| Linux / CI | `~/.local/share/jarvis/memory.json` (or `$XDG_DATA_HOME/jarvis/memory.json`) |
| Override | env `JARVIS_DATA_DIR` |

The file is outside the git repo. Updating Jarvis (`↻` / `jarvis update`) does not wipe it.

Print the path:

```text
jarvis memory path
```

## Use it

HUD or `jarvis brain`:

```text
remember that I prefer brief replies
My name is Ferdinand
list memories
forget m_ab12cd34
what do you remember
```

CLI:

```text
jarvis memory list
jarvis memory add "Prefers brief replies"
jarvis memory forget m_ab12cd34
jarvis memory forget "brief replies"
```

Each chat turn, the orchestrator injects only **relevant** memories (plus standing instructions and the stored name) into the local / web / Grok prompt. Unrelated facts stay on disk.

## Config

`config/memory.yaml` — `enabled`, `max_inject`, `max_memories`, `max_text`.
