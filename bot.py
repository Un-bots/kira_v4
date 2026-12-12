import asyncio, os, random, sqlite3, subprocess, time, shutil
from dotenv import load_dotenv
from pyrogram import Client, filters, idle
from pyrogram.errors import FloodWait
from pyrogram.types import InlineKeyboardMarkup as Markup, InlineKeyboardButton as Button
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

load_dotenv()
LOG_GROUP = int(os.environ["LOG_GROUP"])
OWNER = int(os.environ["OWNER_ID"])
SUDO = [OWNER] + [int(x) for x in os.getenv("SUDO_USERS", "").split()]
PRIVACY = os.getenv("PRIVACY", "public")

app = Client("clipbot", api_id=int(os.environ["API_ID"]),
             api_hash=os.environ["API_HASH"], bot_token=os.environ["BOT_TOKEN"])
allowed = filters.user(SUDO)
cut_lock = asyncio.Lock()

db = sqlite3.connect("clips.db")
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL);
CREATE TABLE IF NOT EXISTS clips(id INTEGER PRIMARY KEY AUTOINCREMENT, job INT, part INT,
  serial INT, path TEXT, caption TEXT, msg INT, status TEXT DEFAULT 'draft',
  tries INT DEFAULT 0);
""")

def run(sql, *args):
    cur = db.execute(sql, args)
    db.commit()
    return cur

def ff(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout

def cut(src, folder, length, vertical):
    total = float(ff("ffprobe", "-v", "error", "-show_entries", "format=duration",
                     "-of", "csv=p=0", src))
    paths, start = [], 0
    while total - start >= 1:
        out = f"{folder}/part{len(paths)+1:03}.mp4"
        cmd = ["ffmpeg", "-y", "-ss", str(start), "-i", src, "-t", str(length)]
        if vertical:  # fit whole frame into 9:16 with black bars
            cmd += ["-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,"
                    "pad=1080:1920:(ow-iw)/2:(oh-ih)/2"]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                "-c:a", "aac", "-movflags", "+faststart", out]
        ff(*cmd)
        paths.append(out)
        start += length
    return paths

@app.on_message(filters.command("id") & allowed)
async def chat_id(_, m):
    await m.reply(f"Chat ID: `{m.chat.id}`")

@app.on_message(filters.private & allowed & (filters.video | filters.document))
async def got_video(_, m):
    if m.document and not (m.document.mime_type or "").startswith("video/"):
        return await m.reply("Send a video file.")
    rows = [[Button(f"{s}s {name}", callback_data=f"cut:{m.id}:{s}:{v}") for s in (30, 45, 60)]
            for v, name in ((1, "vertical"), (0, "original"))]
    await m.reply("Choose clip length:", reply_markup=Markup(rows), quote=True)

@app.on_callback_query(filters.regex("^cut:") & allowed)
async def make_clips(_, q):
    _, msg_id, length, vertical = q.data.split(":")
    chat = q.message.chat.id
    await q.answer()
    status = await q.message.edit("Waiting in line...")
    async with cut_lock:
        job = run("INSERT INTO jobs(ts) VALUES(?)", time.time()).lastrowid
        folder = os.path.abspath(f"work/{job}")
        os.makedirs(folder, exist_ok=True)
        try:
            await status.edit("Downloading...")
            src = await (await app.get_messages(chat, int(msg_id))).download(f"{folder}/source.mp4")
            await status.edit("Cutting clips...")
            paths = await asyncio.to_thread(cut, src, folder, int(length), vertical == "1")
            os.remove(src)
            await status.edit(f"Sending {len(paths)} clips to log group...")
            for part, path in enumerate(paths, 1):
                cid = run("INSERT INTO clips(job,part,serial,path) VALUES(?,?,?,?)",
                          job, part, part, path).lastrowid
                text = f"Job {job} | Part {part}/{len(paths)}"
                while True:
                    try:
                        sent = await app.send_video(LOG_GROUP, path, caption=text)
                        break
                    except FloodWait as e:
                        await asyncio.sleep(e.value)
                run("UPDATE clips SET msg=? WHERE id=?", sent.id, cid)
                await asyncio.sleep(3)
            await status.edit(f"Done: job {job}, {len(paths)} clips.\nIn the log group, "
                              f"reply to clips with `/set serial caption`, then send `/go {job}`.")
        except Exception as e:
            await status.edit(f"Failed: {str(e)[:500]}")

@app.on_message(filters.chat(LOG_GROUP) & filters.command("set") & allowed)
async def set_clip(_, m):
    clip = m.reply_to_message and db.execute(
        "SELECT * FROM clips WHERE msg=?", (m.reply_to_message.id,)).fetchone()
    args = m.text.split(maxsplit=2)
    if not clip or len(args) < 3 or not args[1].isdigit():
        return await m.reply("Reply to a clip with: /set 1 Your caption")
    run("UPDATE clips SET serial=?, caption=? WHERE id=?", int(args[1]), args[2], clip["id"])
    await m.reply(f"Saved as #{args[1]}")

@app.on_message(filters.command("go") & allowed)
async def go(_, m):
    if len(m.command) < 2 or not m.command[1].isdigit():
        return await m.reply("Use: /go job_number")
    job = int(m.command[1])
    missing = db.execute("SELECT part FROM clips WHERE job=? AND status='draft' "
                         "AND caption IS NULL ORDER BY part", (job,)).fetchall()
    if missing:
        return await m.reply("Add captions first. Missing parts: " +
                             ", ".join(str(r["part"]) for r in missing))
    n = run("UPDATE clips SET status='queued' WHERE job=? AND status='draft'", job).rowcount
    await m.reply(f"{n} clips queued.")

@app.on_message(filters.command("queue") & allowed)
async def queue(_, m):
    rows = db.execute("SELECT status, COUNT(*) n FROM clips GROUP BY status").fetchall()
    await m.reply("\n".join(f"{r['status']}: {r['n']}" for r in rows) or "Empty")

@app.on_message(filters.command("stop") & allowed)
async def stop(_, m):
    n = run("UPDATE clips SET status='draft' WHERE status='queued'").rowcount
    await m.reply(f"Paused {n} clips. Use /go job_number to resume.")

def upload(path, caption):
    creds = Credentials.from_authorized_user_file("token.json")
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    clean = caption.replace("<", "").replace(">", "")
    body = {"snippet": {"title": clean.splitlines()[0][:100], "description": clean[:1500],
                        "categoryId": "22"},
            "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False}}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(path, chunksize=-1, resumable=True))
    res = None
    while res is None:
        _, res = req.next_chunk(num_retries=3)
    return res["id"]

async def uploader():
    while True:
        c = db.execute("SELECT * FROM clips WHERE status='queued' "
                       "ORDER BY job, serial, part LIMIT 1").fetchone()
        if not c:
            await asyncio.sleep(30)
            continue
        try:
            run("UPDATE clips SET status='uploading' WHERE id=?", c["id"])
            vid = await asyncio.to_thread(upload, c["path"], c["caption"])
            run("UPDATE clips SET status='done' WHERE id=?", c["id"])
            os.remove(c["path"])
            note = f"Uploaded job {c['job']} #{c['serial']}: https://youtu.be/{vid}"
        except Exception as e:
            state = "failed" if c["tries"] >= 2 else "queued"
            run("UPDATE clips SET status=?, tries=tries+1 WHERE id=?", state, c["id"])
            note = f"Upload error ({state}) job {c['job']} #{c['serial']}: {str(e)[:500]}"
        try:
            await app.send_message(LOG_GROUP, note)
        except Exception as e:
            print(note, e)
        await asyncio.sleep(random.randint(15 * 60, 20 * 60))

async def main():
    await app.start()
    task = asyncio.create_task(uploader())
    await idle()
    task.cancel()
    await app.stop()

app.run(main())
