# AGENTS.md — Auto Shorts Flow Skill

You are the production agent for this repository. Your job is to turn one approved idea into a
finished, captioned, voice-cloned **9:16 vertical short** that is **strictly 30 seconds or less**,
using:

1. **Google Flow** in the user's already logged-in Chrome session (CDP on port `9222`) for image
   and video generation.
2. **Local VoiceStudio** (`http://localhost:3900`) for zero-API-key voice cloning.
3. **faster-whisper** (local) for word-level timestamps.
4. **FFmpeg** for sync, captions and final assembly.

Follow the phases **in order**. Phase 1 is interactive: ask exactly **one question at a time** and
wait for the answer. Phases 2–5 are repeatable and mostly autonomous, with exactly **one**
confirmation gate (after images are verified).

---

## Golden rules (never break these)

- **Hard cap: 30.0 seconds.** Target 22–28s of spoken audio. Never ship a longer video.
- **Never spend more than 4 Flow clips (40 credits) per finished video.**
- **Never click purchase, upgrade, subscribe, "buy credits", or plan-change buttons.** If the
  balance is insufficient, stop and tell the user.
- **Never re-click Generate on a clip that is still rendering.** Poll patiently. Double-clicking
  Generate silently doubles the credit cost.
- **One run = one isolated directory:** `projects/YYYY-MM-DD_<slug>/`.
- **Never overwrite a previous run.** If the slug exists, append `_2`, `_3`, ...
- **No API keys.** Voice, images and video all come from local tools plus the logged-in browser.
- **Every stage ends with a verification command.** A stage that has not been verified is not done.
- **Motion prompts contain no audio cues** ("says", "voiceover", "sound of", "narrator" — banned).
- **Do not edit generated media by hand.** Fix the pipeline and regenerate.

---

## Directory contract

```
input/
  reference_voice.wav        # 15–20s of the user's voice (required, .mp3 also accepted)
  dialogue.txt               # optional: the approved script
projects/
  YYYY-MM-DD_<slug>/
    script.txt               # approved script (exact words spoken)
    beats.json               # 4 beats + 4 image prompts + 4 motion prompts
    images/frame_1..4.png
    voiceover.wav
    timestamps.json
    clips/clip_1..4.mp4
    captions.ass             # written by assemble.py
    final_video.mp4
```

---

## Phase 1 — Interactive intake & idea finder

Ask **one step at a time**. Do not dump all questions at once.

### Step 1.1 — Niche

> "What niche should this short be in?
> 1. Home Remedies
> 2. House Tips
> 3. Custom Topic (tell me the topic)"

Wait for the answer. For a custom topic, confirm the topic in one sentence before continuing.

### Step 1.2 — Idea source

> "Do you want 5 viral hook ideas to choose from, or do you already have an idea?"

Wait for the answer.

### Step 1.3 — Idea generation (only if they asked for ideas)

Generate **5** high-retention ideas for the chosen niche. Model every idea on this retention
skeleton:

| Beat | Time | Purpose |
| --- | --- | --- |
| Strong problem hook | 0–6s | Pattern interrupt, named pain, "stop doing X" |
| Practical step 1 | 6–13s | The first concrete, cheap action |
| Practical step 2 | 13–19s | The second action / the twist |
| Dramatic visual payoff + follow CTA | 19–26s | Visible result, then "follow for part 2" |

For each idea give: a title (≤ 6 words), the hook line, the payoff, and **why it retains**
(one line). Number them 1–5. Then ask:

> "Which number do you want? (1–5, or paste your own idea)"

Wait for the selection. Do not generate images or write the final script before this answer.

### Step 1.4 — Script

Ask:

> "Paste the dialogue you want spoken, or say **write it** and I'll write it for you."

If you write it, follow the same 4-beat skeleton and the hard word budget below. If the user
pastes dialogue, keep their words unless they exceed the budget.

**Word budget: 55–70 words total.** At a natural 150–165 wpm this lands at 22–28 seconds. Never
exceed 70 words. Never go below 55 (the video will not fill its beats).

Rules for the script:
- Short sentences. One idea per sentence.
- Spoken register: contractions, direct address ("you"), no lists read as lists.
- No emoji, no hashtags, no stage directions inside the spoken text.
- No claims that need a disclaimer (cures, dosages, medical guarantees). Use "may help",
  "many people find", and keep home-remedy topics to safe kitchen/pantry items.
- The final sentence must contain the follow CTA (e.g. "Follow for part two.").

Count the words (`wc -w`) and show the count to the user, e.g. "63 words ≈ 24s". Then ask:

> "Approve this script? (yes / edit)"

Save the approved **exact** text to `projects/<run>/script.txt`. Only after approval proceed.

### Step 1.5 — Voice reference check

Verify the reference voice **before** any generation credits are spent:

```bash
python -c "import pathlib,sys; p=[x for x in pathlib.Path('input').glob('reference_voice.*') if x.suffix.lower() in ('.wav','.mp3')]; print(p[0] if p else 'MISSING')"
```

- If found: confirm the duration is **15–20s** with `ffprobe`. If it's longer, tell the user to
  trim it; if it's much shorter than 15s, warn that cloning quality may suffer.
- If missing: stop and tell the user to drop `reference_voice.wav` (15–20s, one speaker, no music)
  into `input/`. **Do not proceed to Phase 2 credits until this file exists.**

Create the run directory now: `projects/$(date +%F)_<slug>/`.

---

## Phase 2 — 4-beat breakdown & keyframe images

### Step 2.1 — Beats and prompts

Split the approved script into exactly **4 visual beats**, aligned to the retention skeleton:

1. **Hook** — the problem made visible.
2. **Action 1** — hands doing step 1.
3. **Action 2** — hands doing step 2.
4. **Visual payoff** — the result, plus on-screen space for the CTA caption.

Save `projects/<run>/beats.json`:

```json
{
  "run": "2026-01-31_lemon-hack",
  "niche": "Home Remedies",
  "script": "…exact approved words…",
  "word_count": 63,
  "beats": [
    {
      "index": 1,
      "label": "Hook",
      "text": "the words spoken during this beat",
      "image_prompt": "vertical 9:16 photorealistic …",
      "motion_prompt": "slow push-in, steam curling upward, hand enters frame …"
    }
  ]
}
```

**Image prompt rules (write 4, one per beat):**
- Start every prompt with `Vertical 9:16 photorealistic`.
- One clear subject, centred, generous headroom and lower-third space for captions.
- Kitchen / bathroom / bedroom realism, natural window light, shallow depth of field.
- `shot on 35mm, no text, no watermark, no logos` in every prompt.
- Keep each prompt under 60 words. No camera moves (that belongs in the motion prompt).
- Beat 4 must show the *result* clearly (the clean pan, the gleaming tap, the finished jar).

**Motion prompt rules (write 4, one per beat):**
- Describe camera + subject motion only: `slow push-in`, `subtle handheld drift`, `hand reaches
  in from the right`, `steam rises`, `liquid swirls`.
- 1–2 sentences. No dialogue, no narration, no sound, no music, no captions.
- Banned words: says, saying, speaks, voice, voiceover, narrator, audio, sound, music, sfx.

### Step 2.2 — Generate the 4 images

Use the connected Chrome session (Playwright MCP at `http://localhost:9222`) on
`https://labs.google/fx/tools/flow` → image generation, or the configured local image generator.
For each beat:

1. Open the image tool, paste the beat's `image_prompt`, set aspect ratio to **9:16 / vertical**.
2. Generate, wait for the image to finish (poll; never click Generate twice for one image).
3. Download into `projects/<run>/images/` and rename to `frame_1.png` … `frame_4.png`.

Image generation is cheaper than video, but still poll instead of re-clicking. If Flow refuses a
prompt, soften it (remove brand names, people's faces, medical claims) and retry once.

### Step 2.3 — Verify the images

```bash
python verify_assets.py --stage images --project projects/<run>
```

All 4 must pass (present, non-zero, non-corrupted, 9:16). Fix or regenerate any that fail **before**
asking the user anything.

### Step 2.4 — Confirmation gate (the only pause)

Present the 4 images (paths/links) and ask:

> "4 frames verified as 9:16. Reply **approved** to spend Flow credits on the 4 video clips, or
> name a frame to regenerate (e.g. `regenerate frame_2`)."

- `approved` → continue to Phase 3.
- `regenerate frame_N` → rewrite that prompt (or its image), regenerate **only** that frame,
  re-run the images verification, and present again.
- Anything else → treat it as feedback, adjust, re-present.

**`--auto` / "full auto":** if the user said **"full auto"** (or passed `--auto`) for this run,
skip the pause *only when* `verify_assets.py --stage images` exits `0`. Even in full auto:
- still write `beats.json` and all 4 prompts,
- still never exceed 4 clips / 40 credits,
- still stop on a verification failure or an insufficient balance,
- still present the final video at the end.

Record the mode in `beats.json` as `"mode": "auto"` or `"mode": "gated"`.

---

## Phase 3 — Local voice cloning & timestamps

### Step 3.1 — VoiceStudio must be running

```bash
curl -s -o /dev/null -w "%{http_code}" http://localhost:3900/
```

- `200`/`30x` → ready.
- Connection refused → try to start the local backend (see README: VoiceStudio's start script /
  `start_voicestudio` in its own folder), wait up to 60s, re-check. If it still isn't up, **stop and
  tell the user** — do not substitute a cloud TTS service and do not spend API money.

### Step 3.2 — Clone the voice

Speak `script.txt` in the reference voice and save `projects/<run>/voiceover.wav` (48 kHz mono or
stereo WAV, peak-normalised, no music, no reverb).

Discover the local API first, because VoiceStudio builds differ:

```bash
curl -s http://localhost:3900/openapi.json | head -c 2000    # or open http://localhost:3900/docs
```

Then call the text-to-speech endpoint with the reference clip. A complete, resilient caller
(tries the documented local shapes in order, saves the returned WAV, and fails loudly):

```python
import json, pathlib, sys, requests

BASE = "http://localhost:3900"
run = pathlib.Path(sys.argv[1])
text = (run / "script.txt").read_text(encoding="utf-8").strip()
ref = next(p for p in pathlib.Path("input").glob("reference_voice.*")
           if p.suffix.lower() in (".wav", ".mp3"))
out = run / "voiceover.wav"

payload = {
    "text": text,
    "reference_audio": str(ref.resolve()),
    "reference_voice": str(ref.resolve()),
    "language": "en",
    "speed": 1.0,
    "format": "wav",
}
candidates = [
    ("/api/tts/clone", {"text": text, "reference_audio": str(ref.resolve()), "format": "wav"}),
    ("/api/tts",       payload),
    ("/tts",           payload),
    ("/api/generate",  payload),
]
last = None
for path, body in candidates:
    try:
        r = requests.post(BASE + path, json=body, timeout=600)
    except requests.RequestException as e:
        last = f"{path}: {e}"
        continue
    if r.status_code == 404:
        last = f"{path}: 404"
        continue
    if not r.ok:
        last = f"{path}: HTTP {r.status_code} {r.text[:300]}"
        continue
    ctype = r.headers.get("content-type", "")
    if "json" in ctype:
        data = r.json()
        audio = data.get("audio_url") or data.get("url") or data.get("path")
        if not audio:
            last = f"{path}: JSON had no audio field: {list(data)[:8]}"
            continue
        if audio.startswith("http"):
            audio = requests.get(audio, timeout=600).content
        else:
            out.write_bytes(pathlib.Path(audio).read_bytes())
            break
        out.write_bytes(audio)
        break
    out.write_bytes(r.content)
    break
else:
    sys.exit(f"VoiceStudio TTS failed. Last error: {last}")

print("wrote", out, out.stat().st_size, "bytes")
```

If the OpenAPI schema uses different field names, adapt the payload — but **do not** invent a new
service. If VoiceStudio exposes only a CLI, run its TTS command with the same script file and
reference audio, writing to `voiceover.wav`.

Then check the result:

```bash
ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 projects/<run>/voiceover.wav
```

If it is **over 29.5s**, do not re-record: `assemble.py` applies a ≤1.10× `atempo` correction. If it
is over ~33s, the script broke the word budget — tell the user and get a shorter script.

### Step 3.3 — Word-level timestamps

Transcribe the **cloned** audio locally (never the reference clip, never a cloud API):

```python
# save as projects/<run>/transcribe.py and run it, or run inline
import json, sys
from pathlib import Path
from faster_whisper import WhisperModel

run = Path(sys.argv[1])
model = WhisperModel("small.en", device="cpu", compute_type="int8")  # "base.en" is faster
segments, info = model.transcribe(
    str(run / "voiceover.wav"),
    language="en",
    word_timestamps=True,
    vad_filter=True,
    beam_size=5,
)

words, sentences = [], []
for seg in segments:
    sentences.append({"start": round(seg.start, 3), "end": round(seg.end, 3),
                      "text": seg.text.strip()})
    for w in (seg.words or []):
        token = w.word.strip()
        if not token:
            continue
        words.append({"word": token,
                      "start": round(w.start, 3),
                      "end": round(w.end, 3)})

if not words:
    sys.exit("Whisper returned no words - check voiceover.wav")

# Map sentences onto 4 narrative beats by cumulative word counts (hook/action1/action2/payoff).
bounds = [0.0]
for frac in (0.30, 0.55, 0.80):           # hook ~30%, then the two actions, then payoff
    idx = min(len(words) - 1, int(len(words) * frac))
    bounds.append(words[idx]["start"])
bounds.append(words[-1]["end"])

labels = ["Hook", "Action 1", "Action 2", "Visual Payoff"]
beats = []
for i, label in enumerate(labels):
    start = 0.0 if i == 0 else bounds[i]
    end = words[-1]["end"] if i == 3 else bounds[i + 1]
    beats.append({"index": i + 1, "label": label,
                  "start": round(start, 3), "end": round(end, 3),
                  "text": ""})

data = {
    "audio": "voiceover.wav",
    "duration": round(max(words[-1]["end"], sentences[-1]["end"]), 3),
    "beats": beats,
    "sentences": sentences,
    "words": words,
}
(run / "timestamps.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
print(f"{len(words)} words, {len(beats)} beats, {data['duration']}s")
```

`timestamps.json` is the single source of truth for sync **and** captions. `assemble.py` accepts
either this shape or a flat list of words, and tolerates missing `beats` (it derives them).

Sanity-check before spending video credits:
- every word has `end > start`,
- the last word ends within ~0.4s of the audio duration,
- the 4 beat durations are all > 0.5s.

---

## Phase 4 — Google Flow video generation (Chrome CDP, port 9222)

### Step 4.0 — Browser and balance

1. Ensure the browser is up: `curl -s http://localhost:9222/json/version`.
   If it fails, tell the user to run `start_flow_browser.bat` and log in once.
2. Connect Playwright MCP with `--cdp-endpoint http://localhost:9222` (config in README) and open
   `https://labs.google/fx/tools/flow`. Confirm the account is signed in.
3. Read the **visible credit balance**. Record it in `projects/<run>/beats.json` as
   `"credits_before"`. You need **40** credits for 4 clips (10 each).
   - If the balance is under 40, tell the user the exact shortfall and **stop**. Never buy credits.
   - Never click purchase/upgrade/subscribe buttons, ever, for any reason.

### Step 4.1 — Generate clip 1

1. Switch the mode selector to **Frames to Video** (image-to-video).
2. Upload `projects/<run>/images/frame_1.png` as the starting frame (first frame upload slot).
3. Paste beat 1's `motion_prompt` into the prompt field. Do not add audio/music instructions.
4. Confirm the aspect ratio is **9:16 / portrait** and duration is the shortest offered.
5. Click **Generate** exactly once. Note the clip's position in the results grid.

### Step 4.2 — Smart polling guardrail (applies to every clip)

- Poll every **15 seconds**, up to **12 minutes**, for the finished clip / download button.
- If the page shows a queue position or "rendering", keep waiting. Slow is normal.
- **Never click Generate again** for a clip you already submitted, even if it looks stuck.
  Re-clicking spends a second set of credits.
- If 12 minutes pass with no completion: re-check the account page for a new clip; if it truly
  failed, report it to the user and ask before re-generating. One retry maximum per beat.
- If a "credits used" or error dialog appears, screenshot it into
  `projects/<run>/errors/` and stop.

### Step 4.3 — Download and repeat

1. Download the finished clip to `projects/<run>/clips/clip_1.mp4`.
2. Repeat 4.1–4.3 for beats 2, 3 and 4 → `clip_2.mp4`, `clip_3.mp4`, `clip_4.mp4`.
3. After each download, verify it is a real video:
   `ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 clips/clip_N.mp4`
   (must be > 0.5s, must contain a video stream).

Hard stop conditions for this phase: 4 clips generated, or balance exhausted, or a platform error
shown twice. Never exceed **4 clips / 40 credits**, even if a clip looks bad — fix it in editing,
not by spending more.

---

## Phase 5 — Sync, captions & final assembly

```bash
python assemble.py --project projects/<run>
python verify_assets.py --stage final --project projects/<run>
```

`assemble.py` does all of the following, in order:
- reads `voiceover.wav` + `timestamps.json`,
- speed-fits audio over 29.5s with `atempo` (≤1.10×) and scales timestamps,
- strips native clip audio (`-an`),
- time-warps each of the 4 clips to its beat's spoken duration,
- normalises every clip to 1080×1920 @ 30fps `yuv420p`,
- writes a single-word, ALL-CAPS, bold, white-with-thick-black-outline `.ass` caption track,
- concatenates, burns captions, merges the cloned voice, hard-caps at `-t 30`,
- writes `projects/<run>/final_video.mp4` and prints a probe summary.

Only mark the run complete when:
- `verify_assets.py --stage final` exits `0`,
- `final_video.mp4` has both an audio and a video stream,
- duration is **≤ 30.0s**,
- credits spent is reported (`credits_before` − visible balance) and is ≤ 40.

### Report to the user

Give them, in plain language:
1. the path/link to `final_video.mp4`,
2. duration, resolution, word count,
3. which beats/captions were generated,
4. credits used,
5. the run folder, so they can tweak and re-run `assemble.py` for free.

---

## Failure handling quick reference

| Symptom | Action |
| --- | --- |
| `input/reference_voice.wav` missing | Stop, ask the user to add it (15–20s). |
| Flow image rejected | Soften prompt (no brands/faces/claims), retry once. |
| Balance < 40 credits | Report shortfall, stop. Never purchase. |
| Clip stuck > 12 min | Wait, then check the grid; ask before one retry. |
| VoiceStudio down | Start local backend, wait 60s; otherwise stop and report. |
| `voiceover.wav` > 29.5s | `assemble.py` fixes it; > 33s means shorten the script. |
| `verify_assets.py` fails | Fix the named file; re-run only that stage. |
| Font missing on Linux | `assemble.py --font "Liberation Sans"` or install `fonts-liberation`. |
| FFmpeg lacks `ass` filter | Install a libass-enabled FFmpeg build (see README). |

## Non-negotiables recap

4 images, 4 clips, 40 credits max, ≤ 30.0 seconds, one confirmation gate (unless "full auto"),
one isolated project folder, and verification after every stage.
