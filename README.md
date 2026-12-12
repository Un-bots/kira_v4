# Clip bot

## Setup
1. VPS: `sudo apt install ffmpeg python3-venv`
2. `python3 -m venv venv && . venv/bin/activate && pip install -r requirements.txt`
3. Rename `env.example` to `.env` and fill it in.
4. Google Cloud: enable YouTube Data API v3, set the OAuth app to "In production",
   create a "Desktop app" OAuth client and save it as `client_secret.json`.
5. On your PC: `pip install google-auth-oauthlib && python auth.py`, sign in, copy `token.json` to the server.
6. Add the bot to the log group as admin, then `python bot.py` and send `/id` in the group.

## Use
- DM the bot a video, pick a length.
- In the log group, reply to each clip: `/set 1 My caption`
- `/go 1` queues job 1. `/queue` shows progress. `/stop` pauses.

The first line of the caption is the YouTube title, the whole caption is the description.
