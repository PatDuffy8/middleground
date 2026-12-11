#!/usr/bin/env python3
"""
reel.py: turn a YouTube video into a Middleground reel of the moments
that matter most to a business viewer.

    python tools/reel.py https://www.youtube.com/watch?v=hs8YWtNQQ40 --cat News --row "Fed meetings" --write

Steps
  1. Pull the video's captions with timestamps (youtube-transcript-api).
  2. Send the transcript to Claude with a business-focused brief; it returns
     scored candidate moments.
  3. Snap each moment to whole caption lines, keep clips 45-150 s, drop
     overlaps, and keep the best N (about one per 4.5 minutes of video).
  4. Print the entry, or with --write add it to index.html (and to a Markets
     row with --row). Review with `git diff`, then commit and push.

Needs ANTHROPIC_API_KEY in the environment. See tools/README.md.
"""
import argparse, json, os, re, sys, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "..", "index.html")
MIN_CLIP, MAX_CLIP = 45, 150
DEFAULT_MODEL = "claude-sonnet-5-5"

BRIEF = """You pick the moments of a long video that are most useful for a busy business professional
(finance students, analysts, founders, managers) who will watch only the best few minutes.

Favour moments with:
- decisions, numbers, forecasts, guidance and what changed since last time
- risks, trade-offs and what the speaker is watching next
- strategy, how a business or market actually works, and hard-won lessons
- a clear contrarian or surprising view, stated plainly
- a direct answer to a sharp question

Skip: greetings, housekeeping, sponsor reads, small talk, repeated points, political horse-race talk,
and anything that only makes sense with the previous minute.

Each moment must stand on its own, start where a thought starts and end where it ends,
and run roughly {lo}-{hi} seconds. Use the timestamps in the transcript exactly.
Return about {want} moments (a few extra is fine: weaker ones will be cut), spread across the whole video,
in time order. Titles: plain, specific, under 60 characters, no quotation marks, no clickbait."""

TOOL = {
    "name": "submit_moments",
    "description": "Submit the chosen moments.",
    "input_schema": {
        "type": "object",
        "properties": {"moments": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "start": {"type": "number", "description": "start, in seconds"},
                "end": {"type": "number", "description": "end, in seconds"},
                "title": {"type": "string"},
                "why": {"type": "string", "description": "one line: why a business viewer should watch this"},
                "score": {"type": "integer", "minimum": 1, "maximum": 10, "description": "usefulness to a business viewer"}
            },
            "required": ["start", "end", "title", "why", "score"]}}},
        "required": ["moments"]}
}

# ---------- 1. Transcript ----------
def video_id(s):
    s = s.strip()
    if re.fullmatch(r"[\w-]{11}", s): return s
    u = urllib.parse.urlparse(s if "://" in s else "https://" + s)
    host = u.netloc.replace("www.", "").replace("m.", "")
    if host == "youtu.be": return u.path[1:12]
    if host.endswith("youtube.com"):
        q = urllib.parse.parse_qs(u.query).get("v")
        if q: return q[0][:11]
        m = re.match(r"/(embed|shorts|live|v)/([\w-]{11})", u.path)
        if m: return m.group(2)
    sys.exit("That doesn't look like a YouTube link.")

def fetch_transcript(vid):
    """List of (start, end, text), whichever version of youtube-transcript-api is installed."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        sys.exit("Install the requirements first: pip install -r tools/requirements.txt")
    try:
        if hasattr(YouTubeTranscriptApi, "get_transcript"):            # 0.x
            raw = YouTubeTranscriptApi.get_transcript(vid, languages=["en", "en-US"])
            rows = [(r["start"], r["start"] + r["duration"], r["text"]) for r in raw]
        else:                                                            # 1.x
            raw = YouTubeTranscriptApi().fetch(vid, languages=["en", "en-US"])
            rows = [(s.start, s.start + s.duration, s.text) for s in raw]
    except Exception as e:
        sys.exit(f"Couldn't get captions for this video ({type(e).__name__}). "
                 "It may have no captions, or YouTube is blocking this network.")
    rows = [(a, b, " ".join(t.replace("\n", " ").split())) for a, b, t in rows if t.strip()]
    if not rows: sys.exit("This video's captions are empty.")
    return rows

def video_info(vid):
    url = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(f"https://www.youtube.com/watch?v={vid}")
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            j = json.load(r)
        return j.get("title") or "YouTube video", j.get("author_name") or ""
    except Exception:
        return "YouTube video", ""

def blocks(rows, span=20):
    """Merge caption lines into ~20 s blocks so the prompt stays small: (start, end, text)."""
    out, cur = [], None
    for a, b, t in rows:
        if cur and a - cur[0] < span:
            cur[1], cur[2] = b, cur[2] + " " + t
        else:
            if cur: out.append(tuple(cur))
            cur = [a, b, t]
    out.append(tuple(cur))
    return out

def mmss(t):
    t = int(t); return f"{t//3600}:{t%3600//60:02d}:{t%60:02d}" if t >= 3600 else f"{t//60}:{t%60:02d}"

# ---------- 2. Ask Claude ----------
def ask_claude(title, channel, duration, rows, want, model):
    try:
        import anthropic
    except ImportError:
        sys.exit("Install the requirements first: pip install -r tools/requirements.txt")
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Set ANTHROPIC_API_KEY first (see tools/README.md).")
    text = "\n".join(f"[{int(a)}s] {t}" for a, b, t in blocks(rows))
    msg = (f"Video: {title}\nChannel: {channel}\nLength: {mmss(duration)} ({int(duration)} seconds)\n\n"
           f"Transcript (each line starts at the time in brackets):\n{text}")
    r = anthropic.Anthropic().messages.create(
        model=model, max_tokens=4000,
        system=BRIEF.format(lo=MIN_CLIP, hi=MAX_CLIP, want=want + 3),
        tools=[TOOL], tool_choice={"type": "tool", "name": "submit_moments"},
        messages=[{"role": "user", "content": msg}])
    for b in r.content:
        if b.type == "tool_use":
            return b.input.get("moments", [])
    sys.exit("The model didn't return any moments.")

# ---------- 3. Clean up ----------
def clean(moments, rows, duration, want):
    starts = [a for a, b, t in rows]
    ends = [b for a, b, t in rows]
    def snap_start(t):  # latest caption start at or before t
        c = [s for s in starts if s <= t + 1]; return c[-1] if c else starts[0]
    def snap_end(t):    # earliest caption end at or after t
        c = [e for e in ends if e >= t - 1]; return c[0] if c else ends[-1]
    good = []
    for m in moments:
        try: s, e = float(m["start"]), float(m["end"])
        except (KeyError, TypeError, ValueError): continue
        if not (0 <= s < duration): continue
        s = snap_start(s)
        e = snap_end(max(e, s + MIN_CLIP))
        if e - s > MAX_CLIP: e = snap_end(s + MAX_CLIP - 10)
        e = min(e, duration)
        if e - s < 20: continue
        title = re.sub(r'["“”]', "", str(m.get("title", "")).strip())[:70] or "Key moment"
        good.append({"start": round(s), "end": round(e), "title": title,
                     "why": str(m.get("why", "")).strip(), "score": int(m.get("score", 5))})
    good.sort(key=lambda m: -m["score"])
    kept = []
    for m in good:                       # best first, no overlaps
        if len(kept) >= want: break
        if all(m["end"] <= k["start"] or m["start"] >= k["end"] for k in kept):
            kept.append(m)
    return sorted(kept, key=lambda m: m["start"])

def clip_count(duration):
    return max(4, min(20, round(duration / 60 / 4.5)))   # 50 min -> 11

# ---------- 4. Output ----------
def entry_js(vid, title, channel, cat, moments):
    ms = ",".join(f"[{m['start']},{m['end']},{json.dumps(m['title'], ensure_ascii=False)}]" for m in moments)
    cat_part = f", cat:{json.dumps(cat)}" if cat else ""
    return (f"  {{ytId:{json.dumps(vid)}, name:{json.dumps(title, ensure_ascii=False)}, "
            f"channel:{json.dumps(channel, ensure_ascii=False)}{cat_part}, moments:[{ms}]}},")

def write_index(vid, line, row):
    with open(INDEX, encoding="utf-8") as f: html = f.read()
    if f'ytId:"{vid}"' in html:
        sys.exit(f"{vid} is already in index.html. Remove its entry first to replace it.")
    marker = "const FEATURED = [\n"
    if marker not in html: sys.exit("Couldn't find the FEATURED list in index.html.")
    html = html.replace(marker, marker + "  /* added by tools/reel.py */\n" + line + "\n", 1)
    if row:
        pat = re.compile(r'(\{title:' + re.escape(json.dumps(row)) + r', ids:\[)')
        if pat.search(html):
            html = pat.sub(lambda m: m.group(1) + json.dumps(vid) + ", ", html, count=1)
        else:
            html = html.replace("const MKT_ROWS = [\n",
                                f"const MKT_ROWS = [\n  {{title:{json.dumps(row)}, ids:[{json.dumps(vid)}]}},\n", 1)
    with open(INDEX, "w", encoding="utf-8") as f: f.write(html)

def main():
    p = argparse.ArgumentParser(description="Turn a YouTube video into a Middleground reel.")
    p.add_argument("url", help="YouTube link or 11-character video id")
    p.add_argument("--cat", default="Business", help='row on the Suggested tab, e.g. "News" or "Business"')
    p.add_argument("--row", help='also add to this Markets row, e.g. "Fed meetings"')
    p.add_argument("--count", type=int, help="number of moments (default: about one per 4.5 minutes)")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--write", action="store_true", help="add the reel to index.html")
    a = p.parse_args()

    vid = video_id(a.url)
    title, channel = video_info(vid)
    rows = fetch_transcript(vid)
    duration = rows[-1][1]
    want = a.count or clip_count(duration)
    print(f"{title} · {channel} · {mmss(duration)} · aiming for {want} moments", file=sys.stderr)

    moments = clean(ask_claude(title, channel, duration, rows, want, a.model), rows, duration, want)
    if not moments: sys.exit("No usable moments came back. Try again, or a different --model.")

    total = sum(m["end"] - m["start"] for m in moments)
    print(f"\nReel: {len(moments)} moments, {mmss(total)} of {mmss(duration)}\n", file=sys.stderr)
    for m in moments:
        print(f"  {mmss(m['start']):>8}-{mmss(m['end']):<8} [{m['score']}] {m['title']}\n{'':21}{m['why']}", file=sys.stderr)
    line = entry_js(vid, title, channel, a.cat, moments)
    if a.write:
        write_index(vid, line, a.row)
        print("\nAdded to index.html. Check it with `git diff`, then commit and push.", file=sys.stderr)
    else:
        print("\nPaste this into the FEATURED list in index.html, or rerun with --write:\n", file=sys.stderr)
        print(line)

if __name__ == "__main__":
    main()
