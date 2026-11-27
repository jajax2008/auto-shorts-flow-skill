# auto-shorts-flow-skill

Turn one idea into a finished, captioned **9:16 vertical short (≤ 30s)** using:

- **Google Flow** in your own logged-in Chrome (no API key, via CDP on port `9222`)
- **VoiceStudio** running locally on port `3900` (voice cloning, no API key)
- **faster-whisper** locally (word-level timestamps)
- **FFmpeg** (sync, single-word captions, final render)

This repo is a **skill**: open it with an AI agent (Freebuff, Claude, Codex) and say
*"run the pipeline"*. The agent reads `AGENTS.md` and drives everything end to end.

---

## What you get

| Output | Where |
| --- | --- |
| 4 vertical keyframes | `projects/<run>/images/frame_1..4.png` |
| 4 Google Flow clips | `projects/<run>/clips/clip_1..4.mp4` |
| Cloned voiceover | `projects/<run>/voiceover.wav` |
| Word + beat timings | `projects/<run>/timestamps.json` |
| Final video | `projects/<run>/final_video.mp4` |

Each run is isolated in `projects/YYYY-MM-DD_<slug>/`, so nothing is ever overwritten.

---

## One-time setup

### 1. FFmpeg (with libass)

You need `ffmpeg` and `ffprobe` on your `PATH`, built **with libass** (required for the burned-in
captions).

**Windows**

```powershell
winget install --id Gyan.FFmpeg -e
```

(or download a "full" build from https://www.gyan.dev/ffmpeg/builds/ and add its `bin` folder to
`PATH`). Close and reopen your terminal, then check:

```bash
ffmpeg -version
ffmpeg -hide_banner -filters | findstr " ass "
```

**macOS**

```bash
brew install ffmpeg
```

**Linux**

```bash
sudo apt update && sudo apt install -y ffmpeg fonts-liberation fonts-dejavu
```

If `ffmpeg -filters | grep ass` prints nothing, your build has no libass — install a different
build, otherwise `assemble.py` will refuse to burn captions.

### 2. Python dependencies

Python **3.10+**.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
```

The first Whisper run downloads its model (a few hundred MB) and caches it locally.

### 3. VoiceStudio (local, port 3900)

VoiceStudio is your local zero-API-key voice cloner. Install it in its own folder and start its
local server so that:

```bash
curl http://localhost:3900/openapi.json
```

returns a schema (or open `http://localhost:3900/docs` in a browser).

Notes:

- Builds differ in endpoint names. `AGENTS.md` (Phase 3) contains a caller that discovers the
  local API and tries the usual shapes. If your build ships a CLI only, use its TTS command with
  `input/reference_voice.wav` as the speaker reference and write `voiceover.wav` directly.
- Keep it on **localhost only**. Nothing about this pipeline needs a public endpoint or an API key.

### 4. Your reference voice (one time)

Record **15–20 seconds** of yourself talking normally — one speaker, no music, no background TV,
no long pauses. Save it as:

```
input/reference_voice.wav
```

`.mp3` also works (`input/reference_voice.mp3`). This is what VoiceStudio clones every run.

### 5. Chrome profile on port 9222

Double-click **`start_flow_browser.bat`** (Windows). It launches Chrome with a dedicated persistent
profile:

```
--remote-debugging-port=9222 --user-data-dir="%USERPROFILE%\FlowBotProfile"
```

Log in to Google **once** in that window and open `https://labs.google/fx/tools/flow`. The profile
is stored in `%USERPROFILE%\FlowBotProfile`, so you stay signed in permanently — just use the same
`.bat` next time.

Verify the debugging port is live:

```bash
curl http://localhost:9222/json/version
```

> macOS/Linux equivalent:
> ```bash
> "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
>   --remote-debugging-port=9222 --user-data-dir="$HOME/FlowBotProfile" \
>   "https://labs.google/fx/tools/flow"
> ```

Keep this Chrome window open for the whole run. Don't use that profile for other browsing while the
agent is driving it.

### 6. Playwright MCP connected to that Chrome

Add this to your MCP client config (Freebuff / Claude Desktop / Codex). It attaches to your existing
logged-in Chrome instead of launching a fresh signed-out one:

```json
{
  "mcpServers": {
    "playwright": {
      "command": "npx",
      "args": [
        "-y",
        "@playwright/mcp@latest",
        "--cdp-endpoint",
        "http://localhost:9222"
      ]
    }
  }
}
```

Freebuff / VS Code style (`mcp.json` in the project, same idea):

```json
{
  "servers": {
    "playwright": {
      "type": "stdio",
      "command": "npx",
      "args": ["-y", "@playwright/mcp@latest", "--cdp-endpoint", "http://localhost:9222"],
      "env": {}
    }
  }
}
```

Restart your agent app after editing the config. Then confirm the agent can see the Flow tab and
your credit balance.

You also need Node.js (18+) so `npx` works: https://nodejs.org

---

## Usage

1. Start VoiceStudio (port `3900`).
2. Start Chrome with `start_flow_browser.bat`, log in to Google once, open Flow.
3. Open this folder in Freebuff / Claude / Codex with the Playwright MCP server enabled.
4. Say:

   > Read AGENTS.md and run the pipeline for a Home Remedies short. Generate 5 ideas.

5. Answer the intake questions (niche → ideas → script → voice check).
6. Review the 4 frames and reply `approved`.
7. Wait for the 4 Flow clips (the agent polls every 15s, up to 12 min each).
8. Collect `projects/<run>/final_video.mp4`.

Say **"full auto"** if you want the agent to skip the frame-approval pause — but only after
`verify_assets.py --stage images` passes.

### Manual re-render (free, no credits)

After any run, tweak `captions.ass` / `timestamps.json` and re-run:

```bash
python assemble.py --project projects/2026-01-31_lemon-hack
python verify_assets.py --stage final --project projects/2026-01-31_lemon-hack
```

### Verify any stage

```bash
python verify_assets.py --stage images --project projects/<run>   # 4 × 9:16 PNGs
python verify_assets.py --stage final  --project projects/<run>   # streams + ≤ 30.0s
```

Both exit non-zero with a clear message when something is wrong, so they work in agent loops.

### `assemble.py` options

```
--project PATH          run folder (required)
--output PATH           override output path (default: <project>/final_video.mp4)
--font NAME             caption font (default "Arial Black"; try "Liberation Sans" on Linux)
--font-size N           caption font size (default 96)
--crf N                 x264 quality, lower = better (default 18)
--preset NAME           x264 preset (default "medium")
--max-duration SECONDS  hard cap (default 30.0)
--margin-v N            caption distance from bottom (default 280)
--no-captions           render without burned captions
--keep-temp             keep intermediate files for debugging
```

---

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `ffmpeg not found` | Install FFmpeg and reopen the terminal. |
| `ass filter unavailable` | Install a libass-enabled FFmpeg build. |
| Captions show boxes/nothing | Font missing. Use `--font "Liberation Sans"` or install Arial Black/Impact. |
| `curl http://localhost:9222/json/version` fails | Chrome wasn't started with `start_flow_browser.bat`, or another Chrome is already using that profile. Close all Chrome windows and relaunch the `.bat`. |
| Agent can't see your Google login | The MCP server must use `--cdp-endpoint http://localhost:9222`; without it Playwright launches a clean browser. |
| VoiceStudio returns 404 | Its API path differs; check `http://localhost:3900/docs` and adjust the payload in AGENTS.md Phase 3. |
| Final video is silent | `voiceover.wav` failed to generate — re-run Phase 3, then `assemble.py`. |
| Video jumps/stutters at beat changes | A clip was replaced manually; re-run `assemble.py` so all 4 are normalised. |
| Everything is one word per frame | Whisper found no words — check the voiceover has actual speech, not silence. |

---

## Cost & safety

- 4 clips × 10 credits = **40 credits maximum per video**. The agent stops if the balance is lower.
- No purchase/upgrade buttons are ever clicked by the agent.
- No API keys, no cloud TTS, no uploads: voice cloning and transcription are local.
- Adding new credits to your Google account is entirely up to you, in the browser, by hand.

## Files

```
AGENTS.md               agent pipeline (the actual skill)
README.md               this setup guide
start_flow_browser.bat  persistent Chrome profile + CDP on 9222
verify_assets.py        pre-flight / post-render checks
assemble.py             sync + captions + FFmpeg render
requirements.txt        Python deps
input/                  reference_voice.wav (+ optional dialogue.txt)
projects/               one folder per run
```
