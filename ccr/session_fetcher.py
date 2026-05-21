"""
Fetch sessions and messages from the Blind Companion Supabase backend.

Lifted from session_watcher.py — same URL, same anon key, same schema.
This module is read-only; it never writes to Supabase.

Public API:
  - list_recent_sessions(limit=10) -> list of dicts
  - fetch_session_messages(session_id) -> list of (speaker, text)
  - prompt_session_choice() -> session_id or None
"""

import json
import os
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Supabase connection for the Blind Companion demo backend. These default
# to the demo project; override via SUPABASE_URL / SUPABASE_ANON_KEY in
# .env to point at a different backend. The anon key is a public,
# client-side key (the kind embedded in the mobile app) — row-level
# security protects the data; it is not a secret.
SUPABASE_URL = os.getenv(
    "SUPABASE_URL", "https://asqpjwcjqbxcafefqqli.supabase.co")
APIKEY = os.getenv("SUPABASE_ANON_KEY", (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImFzcXBqd2NqcWJ4Y2FmZWZxcWxpIiwi"
    "cm9sZSI6ImFub24iLCJpYXQiOjE3MzgzMjA3NzAsImV4cCI6MjA1Mzg5Njc3MH0."
    "g6As5qWOP286qBb7dwCLkcbc_Kn9c6p2XNmGfpBimEM"
))
HEADERS = {
    "apikey": APIKEY,
    "Authorization": f"Bearer {APIKEY}",
    "Accept": "application/json",
}

HUMAN_NAME = "Human"
HUMANOID_NAME = "Humanoid"

_SSML_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _supabase_get(path: str):
    url = f"{SUPABASE_URL}/rest/v1/{path}"
    req = Request(url, headers=HEADERS, method="GET")
    try:
        with urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"[HTTP {e.code}] {url}\n  {body[:200]}", file=sys.stderr)
        return None
    except URLError as e:
        print(f"[Network error] {url}: {e}", file=sys.stderr)
        return None


def _clean_text(s: str) -> str:
    if not s:
        return ""
    s = _SSML_RE.sub(" ", s)
    s = s.replace("&apos;", "'").replace("&quot;", '"').replace("&amp;", "&")
    return _WS_RE.sub(" ", s).strip()


def list_recent_sessions(limit: int = 10):
    """Return up to `limit` most recent completed sessions, newest first.
    Each entry has keys: id, created_at, device_id."""
    rows = _supabase_get(
        f"sessions?status=eq.done&order=created_at.desc&limit={limit}"
        f"&select=id,created_at,device_id"
    )
    return rows or []


def fetch_latest_session():
    """Return the single most recent completed session, or None."""
    rows = list_recent_sessions(limit=1)
    return rows[0] if rows else None


def fetch_session_messages(session_id: str):
    """Return [(speaker, text), ...] in turn order for a session.
    Each row in the messages table is one Human-Humanoid exchange:
    prompt is the Human's utterance, response is the Humanoid's.
    """
    rows = _supabase_get(
        f"messages?session_id=eq.{session_id}"
        f"&order=created_at.asc&select=*"
    )
    if not rows:
        return []
    out = []
    for row in rows:
        prompt = _clean_text(row.get("prompt", ""))
        response = _clean_text(row.get("response", ""))
        if prompt:
            out.append((HUMAN_NAME, prompt))
        if response:
            out.append((HUMANOID_NAME, response))
    return out


def prompt_session_choice():
    """
    Interactive picker. Returns one of:
      ("latest", session_id)
      ("specific", session_id)
      ("new", None)              # user wants to wait — CCR doesn't support this yet
      (None, None)               # user aborted
    """
    print()
    print("=" * 60)
    print("Which session do you want to analyze?")
    print("=" * 60)
    print("  [1] LATEST completed conversation")
    print("  [2] Pick a SPECIFIC session from a list")
    print("  [3] Wait for a NEW conversation, then auto-run")
    print()
    choice = input("Choice [1/2/3] (default 1): ").strip() or "1"

    if choice == "1":
        s = fetch_latest_session()
        if not s:
            print("No completed sessions found.")
            return (None, None)
        print(f"Selected latest: {s['id']}  ({s['created_at']})")
        return ("latest", s["id"])

    if choice == "2":
        recent = list_recent_sessions(limit=10)
        if not recent:
            print("No completed sessions found.")
            return (None, None)
        print("\nRecent completed sessions:")
        for i, s in enumerate(recent, 1):
            print(f"  [{i}] {s['created_at']}  device={s.get('device_id', '?')}  "
                  f"id={s['id']}")
        idx = input(f"\nPick a number [1-{len(recent)}]: ").strip()
        try:
            i = int(idx) - 1
            if 0 <= i < len(recent):
                sid = recent[i]["id"]
                print(f"Selected: {sid}")
                return ("specific", sid)
        except ValueError:
            pass
        print("Invalid choice.")
        return (None, None)

    if choice == "3":
        return _wait_for_new_session()

    print("Invalid choice.")
    return (None, None)


def _wait_for_new_session(poll_seconds: int = 5):
    """Poll Supabase for a newly-completed session that wasn't present
    when we started waiting. Returns ("new", session_id) once one
    appears, or (None, None) on Ctrl+C / unreachable backend."""
    import time

    print()
    print("Waiting for a NEW completed conversation. Press Ctrl+C to abort.")
    initial = list_recent_sessions(limit=10)
    if initial is None:
        print("Could not contact Supabase. Aborting.")
        return (None, None)
    seen_ids = {s["id"] for s in initial}
    latest_initial = initial[0]["created_at"] if initial else "(none)"
    print(f"Snapshot: {len(seen_ids)} existing session(s). "
          f"Most recent before wait: {latest_initial}")
    print(f"Polling every {poll_seconds}s...")

    spinner = "|/-\\"
    ticks = 0
    try:
        while True:
            time.sleep(poll_seconds)
            ticks += 1
            print(f"  waiting {spinner[ticks % 4]}", end="\r", flush=True)
            current = list_recent_sessions(limit=10)
            if current is None:
                continue
            new_rows = [s for s in current if s["id"] not in seen_ids]
            if new_rows:
                print()
                # Most recent new session
                new_rows.sort(key=lambda s: s["created_at"], reverse=True)
                sid = new_rows[0]["id"]
                print(f"New session detected: {sid}  ({new_rows[0]['created_at']})")
                return ("new", sid)
    except KeyboardInterrupt:
        print("\nAborted.")
        return (None, None)
