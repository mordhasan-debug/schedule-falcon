#!/usr/bin/env python3
"""One-off login on Mohamed's own Mac, using macOS pop-up dialogs for input.
Saves the session to session.txt and prints the ids of the schedule groups.
Run: .venv/bin/python login.py"""
import asyncio
import subprocess
from telethon import TelegramClient
from telethon.sessions import StringSession


def ask(prompt, hidden=False, default=""):
    script = (
        f'text returned of (display dialog "{prompt}" default answer "{default}"'
        f'{" with hidden answer" if hidden else ""} buttons {{"OK"}} default button "OK")'
    )
    while True:
        out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if out.returncode != 0:
            raise SystemExit("Cancelled")
        if out.stdout.strip():
            return out.stdout.strip()


import re

while True:
    s = ask("Telegram API ID (number from my.telegram.org)")
    if s.isdigit():
        api_id = int(s)
        break
while True:
    # not hidden, so a wrong paste can be seen; it is only the app hash, not your login
    api_hash = ask("Telegram API hash: paste the 32 character hash (Cmd+V)").strip()
    if re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
        break
    ask(f"That was {len(api_hash)} characters, it must be exactly 32 letters and digits. Copy it again from my.telegram.org, then click OK.")


async def main():
    client = TelegramClient(StringSession(), api_id, api_hash)
    await client.start(
        phone=lambda: ask("Your Telegram phone number, with country code, e.g. +960..."),
        code_callback=lambda: ask("Login code Telegram just sent you"),
        password=lambda: ask("Telegram two-step password (if you set one)", hidden=True),
    )
    print("Groups matching the schedule names:")
    async for d in client.iter_dialogs():
        if "schedule" in (d.name or "").lower():
            print(f"  {d.id}\t{d.name}")
    open("session.txt", "w").write(client.session.save())
    open("api.txt", "w").write(f"{api_id}\n{api_hash}\n")
    print("Session saved to session.txt (private, never share it).")
    await client.disconnect()


asyncio.run(main())
