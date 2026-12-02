#!/usr/bin/env python3
"""Check the source Telegram group (as Mohamed's own account) and copy new posts
to the target group through @SchedFalconBot. Runs once and exits; GitHub Actions
runs it every 5 minutes. State (last copied message id) lives in state.json.

Env: TG_API_ID, TG_API_HASH, TG_SESSION (Telethon StringSession),
     BOT_TOKEN, SOURCE_CHAT_ID, TARGET_CHAT_ID
"""
import asyncio
import io
import json
import os
import sys
import urllib.request
import uuid

from telethon import TelegramClient
from telethon.sessions import StringSession

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")
BOT = os.environ["BOT_TOKEN"]
TARGET = os.environ["TARGET_CHAT_ID"]
SOURCE = int(os.environ["SOURCE_CHAT_ID"])
ALERT = os.environ.get("ALERT_CHAT_ID", "")


def alert(text):
    if ALERT:
        try:
            bot_call("sendMessage", {"chat_id": ALERT, "text": text})
        except Exception as e:
            print("alert failed:", e)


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


async def run(state):
    last = state.get("last_id")
    client = TelegramClient(StringSession(os.environ["TG_SESSION"]),
                            int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"])
    await client.connect()
    if not await client.is_user_authorized():
        return "Telegram login expired. Log in again and update the TG_SESSION secret."
    if last is None:
        # first run: start from now, do not copy old history
        latest = await client.get_messages(SOURCE, limit=1)
        state["last_id"] = latest[0].id if latest else 0
        json.dump(state, open(STATE, "w"))
        print("initialised at", state["last_id"])
        await client.disconnect()
        return None
    error = None
    msgs = [m async for m in client.iter_messages(SOURCE, min_id=last, reverse=True, limit=50)]
    for m in msgs:
        caption = m.message or ""
        if m.photo or m.document or m.video:
            data = await client.download_media(m, file=bytes)
            if m.photo:
                name, method, field = "schedule.jpg", "sendPhoto", "photo"
            else:
                name = (m.file.name if m.file and m.file.name else "file")
                method, field = "sendDocument", "document"
            r = bot_call(method, {"chat_id": TARGET, "caption": caption[:1024]}, (field, name, data))
        elif caption:
            r = bot_call("sendMessage", {"chat_id": TARGET, "text": caption})
        else:
            state["last_id"] = m.id
            continue
        if not r.get("ok"):
            print("copy failed for", m.id, r.get("description"))
            error = f"Could not copy post {m.id}: {r.get('description')}"
            break  # keep last_id so it retries next run
        print("copied", m.id)
        state["last_id"] = m.id
    json.dump(state, open(STATE, "w"))
    await client.disconnect()
    return error


async def main():
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    try:
        error = await run(state)
    except Exception as e:
        error = f"{type(e).__name__}: {str(e)[:150]}"
    if error:
        if not state.get("alerted"):
            alert("Schedule Falcon problem: " + error)
            state["alerted"] = True
        json.dump(state, open(STATE, "w"))
        sys.exit(1)
    if state.get("alerted"):
        alert("Schedule Falcon is working again.")
        state["alerted"] = False
        json.dump(state, open(STATE, "w"))


asyncio.run(main())
