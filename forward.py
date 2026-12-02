#!/usr/bin/env python3
"""Watch the source Telegram group (as Mohamed's own account) and copy new posts
to the target group through @SchedFalconBot.

GitHub Actions starts this and it keeps running for LOOP_MINUTES, checking every
POLL_SECONDS, then exits so the workflow can start the next run (self chaining).
LOOP_MINUTES=0 means a single pass. State (last copied message id) lives in
state.json and is committed after every copy, so a crash never repeats a post.

Env: TG_API_ID, TG_API_HASH, TG_SESSION, BOT_TOKEN, SOURCE_CHAT_ID,
     TARGET_CHAT_ID, ALERT_CHAT_ID (optional), LOOP_MINUTES, POLL_SECONDS
"""
import asyncio
import io
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

from telethon import TelegramClient
from telethon.sessions import StringSession

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
BOT = os.environ["BOT_TOKEN"]
TARGET = os.environ["TARGET_CHAT_ID"]
SOURCE = int(os.environ["SOURCE_CHAT_ID"])
ALERT = os.environ.get("ALERT_CHAT_ID", "")
LOOP_MINUTES = float(os.environ.get("LOOP_MINUTES", "0"))
POLL_SECONDS = float(os.environ.get("POLL_SECONDS", "60"))


def bot_call(method, fields, file=None):
    """POST multipart to the Bot API. file = (field, filename, bytes) or None."""
    boundary = uuid.uuid4().hex
    body = io.BytesIO()
    for k, v in fields.items():
        body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    if file:
        field, name, data = file
        body.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{name}\"\r\nContent-Type: application/octet-stream\r\n\r\n".encode())
        body.write(data)
        body.write(b"\r\n")
    body.write(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT}/{method}", data=body.getvalue(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.load(e)


def alert(text):
    if ALERT:
        try:
            bot_call("sendMessage", {"chat_id": ALERT, "text": text})
        except Exception as e:
            print("alert failed:", e)


def save_state(state):
    with open(STATE, "w") as f:
        json.dump(state, f)
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    git = lambda *a: subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True)
    git("add", "state.json")
    if git("diff", "--cached", "--quiet").returncode != 0:
        git("commit", "-m", "update state")
        for _ in range(3):
            git("pull", "--rebase", "-q", "origin", "main")
            if git("push", "-q", "origin", "HEAD:main").returncode == 0:
                break


async def scan(client, state):
    """One pass. Returns an error string or None."""
    last = state.get("last_id")
    if last is None:
        # first ever run: start from now, do not copy old history
        latest = await client.get_messages(SOURCE, limit=1)
        state["last_id"] = latest[0].id if latest else 0
        save_state(state)
        print("initialised at", state["last_id"], flush=True)
        return None
    msgs = [m async for m in client.iter_messages(SOURCE, min_id=last, reverse=True, limit=50)]
    for m in msgs:
        caption = m.message or ""
        if m.photo or m.document or m.video:
            data = await client.download_media(m, file=bytes)
            if m.photo:
                name, method, field = "schedule.jpg", "sendPhoto", "photo"
            else:
                name = m.file.name if m.file and m.file.name else "file"
                method, field = "sendDocument", "document"
            r = bot_call(method, {"chat_id": TARGET, "caption": caption[:1024]}, (field, name, data))
        elif caption:
            r = bot_call("sendMessage", {"chat_id": TARGET, "text": caption})
        else:
            state["last_id"] = m.id
            save_state(state)
            continue
        if not r.get("ok"):
            print("copy failed for", m.id, r.get("description"), flush=True)
            return f"Could not copy post {m.id}: {r.get('description')}"  # retried next pass
        print("copied", m.id, flush=True)
        state["last_id"] = m.id
        save_state(state)
    return None


def report(state, error):
    """Alert once per problem, and once when it recovers."""
    if error and not state.get("alerted"):
        alert("Schedule Falcon problem: " + error)
        state["alerted"] = True
        save_state(state)
    elif not error and state.get("alerted"):
        alert("Schedule Falcon is working again.")
        state["alerted"] = False
        save_state(state)


async def main():
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    client = TelegramClient(StringSession(os.environ["TG_SESSION"]),
                            int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"])
    await client.connect()
    if not await client.is_user_authorized():
        report(state, "Telegram login expired. Log in again and update the TG_SESSION secret.")
        sys.exit(1)
    deadline = time.time() + LOOP_MINUTES * 60
    error = None
    while True:
        try:
            error = await scan(client, state)
        except Exception as e:
            error = f"{type(e).__name__}: {str(e)[:150]}"
            print("scan error:", error, flush=True)
        report(state, error)
        if time.time() + POLL_SECONDS >= deadline:
            break
        await asyncio.sleep(POLL_SECONDS)
    await client.disconnect()
    if error:
        sys.exit(1)


asyncio.run(main())
