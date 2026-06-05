<div align="center">

<img src="assets/banner.svg" alt="YouTube MCP" width="100%" />

<br/>

**A production-grade [MCP](https://modelcontextprotocol.io) server for YouTube transcripts and metadata — built to survive YouTube's caption-API changes.**

<br/>

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/MCP-compatible-7C4DFF)](https://modelcontextprotocol.io)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e.svg)](LICENSE)
[![Type-checked: mypy strict](https://img.shields.io/badge/mypy-strict-2a6db0.svg)](https://mypy-lang.org/)
[![Linted: Ruff](https://img.shields.io/badge/lint-ruff-D7FF64?logo=ruff&logoColor=black)](https://docs.astral.sh/ruff/)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-ff4b45.svg)](https://github.com/Swanta8/youtube-mcp/pulls)

[Why this one](#-why-this-one) · [Tools](#-what-it-exposes) · [Install](#-install) · [Tool reference](#-tool-reference) · [Errors](#-errors) · [Architecture](#-architecture)

</div>

---

## ✨ Why this one

Most existing YouTube transcript MCP servers break silently when YouTube changes its caption APIs. This one is built to survive those changes:

| What goes wrong elsewhere | What this server does instead |
|---|---|
| Old scrapers return 0-char transcripts on success | Returns a structured `TranscriptResult` with `char_count`; raises `no_transcripts_available` if zero |
| Asking for `lang=nl` errors out when the video has only `en` | Smart fallback: manual → auto-generated → auto-translation → default language with `was_fallback=true` |
| One broken engine breaks everything | Two engines (`youtube-transcript-api` primary, `yt-dlp` fallback) — fallback fires automatically |
| Generic error strings | Typed errors: `video_not_found`, `no_transcripts_available`, `region_blocked`, `rate_limited`, `network_error`, `all_engines_failed` (with per-engine details) |
| Stale within a year | `yt-dlp` is the gold-standard YouTube tool with weekly updates |

## 🧰 What it exposes

Five MCP tools, every one returns a strict Pydantic model:

| Tool | What it does |
|---|---|
| **`get_transcript`** | Transcript text in `plain` / `paragraphs` / `srt` / `vtt` format, with optional `include_timestamps` and `strip_ads` (SponsorBlock filtering). |
| **`get_video_info`** | Title, channel, channel_id, duration, upload_date, view_count, description, chapters, and the lists of manual + auto-generated transcript languages. |
| **`list_available_transcripts`** | Three buckets: `manual`, `auto_generated`, `translatable_to`. |
| **`search_in_transcript`** | Find substring matches with surrounding context and deep links of the form `https://youtu.be/<id>?t=<seconds>`. |
| **`get_chapters`** | Chapter list (title, start_time, end_time). |

## 📦 Install

> Works on **macOS, Linux, and Windows**. Total time: **~5 minutes**.

### 1. Install `uv`

`uv` is a fast Python package manager from Astral. It also installs Python for you, so you don't need to install Python separately.

| OS | Command |
|---|---|
| **macOS** (Homebrew) | `brew install uv` |
| **macOS / Linux** (no Homebrew) | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| **Windows** (PowerShell) | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| **Windows** (winget) | `winget install --id=astral-sh.uv -e` |

Verify:

```bash
uv --version
```

### 2. Get the code

```bash
git clone https://github.com/Swanta8/youtube-mcp.git
cd youtube-mcp
```

> Or download the ZIP from GitHub (**Code ▸ Download ZIP**) and `cd` into the unzipped folder.

### 3. Install dependencies

```bash
uv sync
```

That's it — `uv sync` creates a `.venv`, downloads a matching Python if you don't have 3.11+, and installs `mcp`, `pydantic`, `youtube-transcript-api`, `yt-dlp`, and `httpx`.

### 4. Find the absolute path to `uv`

You need the **full path** because Claude Desktop spawns its MCP subprocesses from a GUI context that doesn't inherit your shell's `PATH`.

| OS | Command | Typical result |
|---|---|---|
| macOS / Linux | `which uv` | `/opt/homebrew/bin/uv` or `/usr/local/bin/uv` or `~/.local/bin/uv` |
| Windows (PowerShell) | `(Get-Command uv).Source` | `C:\Users\<you>\.local\bin\uv.exe` |

Note the exact path printed — you'll paste it in step 6.

### 5. Find your Claude Desktop config

| OS | Path |
|---|---|
| **macOS** | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| **Windows** | `%APPDATA%\Claude\claude_desktop_config.json` |
| **Linux** | `~/.config/Claude/claude_desktop_config.json` |

If the file doesn't exist, create it with the contents shown in step 6.

### 6. Add the server to the config

Open the file in any text editor and add a `youtube-transcript` entry under `mcpServers`. **If the file already has other servers, only add the `"youtube-transcript": { ... }` block — don't replace anything else.**

```json
{
  "mcpServers": {
    "youtube-transcript": {
      "command": "/absolute/path/to/uv",
      "args": [
        "--directory",
        "/absolute/path/to/youtube-mcp",
        "run",
        "youtube-mcp-server"
      ]
    }
  }
}
```

Replace **both** absolute paths:
- `command` → the path you got from step 4
- `args[1]` → the full path to where you cloned the repo (e.g. `/Users/jane/code/youtube-mcp` or `C:\\Users\\jane\\code\\youtube-mcp`)

> **Windows note:** in JSON, escape backslashes (`\\`) or use forward slashes (`C:/Users/...`).

### 7. Restart Claude Desktop

Fully quit (⌘Q / right-click tray icon → Quit), then reopen. Mid-conversation reloads don't pick up MCP config changes.

### 8. Verify it's working

Ask Claude:

> Get the transcript of https://www.youtube.com/watch?v=dQw4w9WgXcQ in English.

You should see Claude call the `get_transcript` tool and return the lyrics. If you also want to check the new tools work:

> Which transcript languages does that video have?
> Search the transcript for "never gonna".

<details>
<summary><b>🛠️ Troubleshooting</b></summary>

<br/>

| Symptom | Fix |
|---|---|
| "Server failed to start" / nothing appears in tool list | Double-check both absolute paths in the config. Make sure `uv sync` was run inside the cloned repo. Quit and reopen Claude Desktop fully. |
| `uv: command not found` after install | Open a fresh terminal — installers add to `PATH` but existing shells don't see the change. On macOS, also check `echo $PATH` includes `~/.local/bin`. |
| "Module 'youtube_mcp' not found" in the Claude Desktop logs | The `--directory` path is wrong, or `uv sync` hasn't run there yet. |
| Tool calls hang for >30s | First run is slow (yt-dlp can take a moment). If it stays slow, check the video isn't age-restricted/private. |
| Want to see what the server is doing | Tail Claude Desktop's MCP logs: `tail -f ~/Library/Logs/Claude/mcp*.log` (macOS) |

To rule out Claude Desktop and test the server directly, run the following from the project directory:

```bash
uv run python -c "import asyncio; from youtube_mcp.server import _get_transcript_impl, _GetTranscriptInput; print(asyncio.run(_get_transcript_impl(_GetTranscriptInput(url='https://www.youtube.com/watch?v=dQw4w9WgXcQ', strip_ads=False))).text[:200])"
```

If that prints text, the server works — the problem is in the Claude Desktop wiring (most often: wrong absolute paths in step 6).

</details>

## 🚀 Try it

```text
Get the transcript of https://www.youtube.com/watch?v=dQw4w9WgXcQ in English.
```

```text
What chapters does https://youtu.be/jNQXAC9IVRw have?
```

```text
Which transcript languages does this video have? https://www.youtube.com/watch?v=dQw4w9WgXcQ
```

## 📖 Tool reference

### `get_transcript`

| Param | Type | Default | Notes |
|---|---|---|---|
| `url` | string | required | Any YouTube URL form or 11-char bare ID |
| `lang` | string \| null | `"en"` | BCP-47-ish code. `null` = take the video's default |
| `include_timestamps` | bool | `false` | When `true`, response includes per-segment `[{text, start, duration}]` |
| `strip_ads` | bool | `true` | Remove SponsorBlock-flagged segments (sponsor/intro/outro/self-promo/interaction/preview) |
| `format` | `plain` \| `paragraphs` \| `srt` \| `vtt` | `plain` | Output shape of `text` |

**Response (`TranscriptResult`):**

```jsonc
{
  "video_id": "dQw4w9WgXcQ",
  "title": "...",
  "channel": "...",
  "duration_seconds": 212,
  "requested_lang": "en",
  "returned_lang": "en",
  "was_fallback": false,           // true if returned_lang != requested_lang
  "was_auto_generated": false,
  "was_auto_translated": false,    // true if YouTube auto-translated
  "engine_used": "youtube-transcript-api",  // or "yt-dlp"
  "format": "plain",
  "char_count": 1234,
  "segment_count": 42,
  "text": "...",
  "segments": null,                // [{text, start, duration}, ...] when include_timestamps=true
  "sponsorblock_filtered": true,
  "sponsorblock_segments_removed": 3
}
```

### `get_video_info`

Returns title, channel, channel_id, duration, upload_date (ISO YYYY-MM-DD), view_count, description, chapters, and the lists of manual + auto-generated caption languages.

### `list_available_transcripts`

Returns three lists: `manual`, `auto_generated`, `translatable_to`. Each item is `{ "code": "...", "name": "..." }`.

## ⚠️ Errors

Every error response includes an `error_type` field. Always one of:

| `error_type` | Meaning |
|---|---|
| `invalid_video_id` | URL didn't yield an 11-char video ID |
| `video_not_found` | Deleted, private, or invalid video |
| `no_transcripts_available` | Video exists but has zero captions; response includes `available_languages` |
| `region_blocked` | Age-restricted, geo-blocked, or po-token required |
| `rate_limited` | YouTube rate-limited the request; back off before retrying |
| `network_error` | Transport-level failure |
| `all_engines_failed` | Both engines failed; response includes per-engine `error_type` + message |

Errors are surfaced as MCP tool errors with a structured JSON tail in the message:

```
no_transcripts_available: Video 'abc' has no usable transcripts. Available languages: en, es
{"error_type": "no_transcripts_available", "video_id": "abc", "available_languages": ["en", "es"]}
```

## 🏗️ Architecture

```
URL/ID ──► url_parser ──► video_id
                              │
                              ▼
                    TranscriptOrchestrator
                              │
              ┌───────────────┴───────────────┐
              ▼                               ▼
   1. youtube-transcript-api      (on failure) 2. yt-dlp
              │                               │
              └──────────────┬────────────────┘
                             ▼
                       EngineResult
                             │
                   ┌─────────┼─────────┐
                   ▼         ▼         ▼
            SponsorBlock   formatters  metadata (yt-dlp)
                             │
                             ▼
                      TranscriptResult
```

- **Primary engine** (`youtube-transcript-api`): fastest, ~90% of cases.
- **Fallback engine** (`yt-dlp`): handles age-restricted, certain regional blocks, new caption formats — anything the primary library doesn't yet parse.
- **Both fail?** You get `all_engines_failed` with per-engine error details. Never a silent empty response.

## 🧑‍💻 Development

```bash
uv sync --extra dev                          # install deps (incl. mypy + ruff)
uv run mypy src/youtube_mcp                  # strict type-check
uv run ruff check src                        # lint
```

Project layout:

```
src/youtube_mcp/
├── __init__.py
├── server.py             # FastMCP server, tool definitions
├── url_parser.py         # URL → video_id parser
├── transcript.py         # dual-engine orchestrator
├── engines/
│   ├── __init__.py       # shared EngineResult dataclass
│   ├── transcript_api.py # primary engine (youtube-transcript-api)
│   └── ytdlp.py          # fallback engine + JSON3/VTT parsers
├── metadata.py           # yt-dlp metadata fetch
├── sponsorblock.py       # SponsorBlock client + segment filter
├── formatters.py         # plain / paragraphs / srt / vtt
├── models.py             # Pydantic response models
└── errors.py             # typed error hierarchy
```

## 📄 License

[MIT](LICENSE) © Jimme Jon-Ming

<div align="center">
<br/>
<sub>Built with ❤️ for the <a href="https://modelcontextprotocol.io">Model Context Protocol</a></sub>
</div>
