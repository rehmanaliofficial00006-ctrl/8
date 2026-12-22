"""YouTube lookup shared by both chat clients."""
import asyncio
import json
import sys


async def search_youtube(query, limit=5):
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "yt_dlp", f"ytsearch{limit}:{query}",
            "--dump-json", "--flat-playlist", "--no-playlist",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            raise
    except (OSError, asyncio.TimeoutError) as exc:
        print(f"[YouTube] Search failed: {type(exc).__name__}")
        return []

    results = []
    for line in stdout.splitlines():
        try:
            data = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(data, dict) or not data.get("id"):
            continue
        vid = data["id"]
        results.append({
            "id": vid, "title": data.get("title") or query,
            "channel": data.get("channel") or data.get("uploader") or "",
            "url": f"https://www.youtube.com/watch?v={vid}",
            "duration": data.get("duration_string") or "?",
        })
        if len(results) == limit:
            break
    return results
