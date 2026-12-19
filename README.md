# Ongoing Story Board (Kurigram + MongoDB + Render)

## 1. Create
- Telegram: create the bot (BotFather) and 3 private channels, add the bot as **admin** in all:
  - **DB channel** – episodes + posters are stored here (bot copies from here)
  - **Log channel** – start/new-user/index/ad/error logs + daily backup file
  - **Update channel** – "new episode added" posts (optional, can be public)
- MongoDB Atlas free cluster -> copy the connection string.

## 2. Deploy on Render (free)
New Web Service -> connect the repo -> it reads `render.yaml`. Fill the env vars from `.env.sample`.
`PYTHON_VERSION=3.11.9` is already in render.yaml. Health check path: `/health`.
Optional: add an UptimeRobot ping on `https://<your-app>.onrender.com/health` (more reliable than the built-in self-ping).

## 3. If the bot gets banned / copyright
Make a new bot -> change only `BOT_TOKEN` in Render env -> redeploy. Everything (stories, episodes, batches,
settings, users) is in MongoDB. Add the new bot as admin in the DB/Log/Update channels.
Posters and episodes are re-resolved from the DB channel messages, so old file_ids are not needed.
If a CHANNEL is lost, episodes in it are lost too - keep the daily backup + a second copy of your files.

## 4. Upload episodes
Post files in the DB channel with caption (or file name): `Story Name Ep 12`.
The bot indexes them, matches/creates the story, builds 10-episode batches, and posts an update (one post per upload burst).
Missing pattern? You get a log message. Set the poster from /stories -> story -> Poster.

## 4b. Story card, share link, bottom buttons
/addstory asks: name -> poster -> platform -> genre -> total episodes -> status. Then it shows the
"New story added!" text with a **shareable link** (`t.me/<bot>?start=story_xxxxxxxx`) and a button to post it in the update channel.
Opening the link (or tapping a story) shows poster + details and the bottom buttons:
`Files Ep 1 To 100`, `Files Ep 101 To 201`, VIEW ALL, (LATEST EPISODE for ongoing), FULL DELIVERY (ALL FILES), CANCEL.
Batch buttons come from the story panel: set **Batch size** (e.g. 100) or use **Manual batch** (any ranges like `1-100`, `101-201`).
Panel also has Platform / Genre / Total eps / Share link / Post to channel.

## 4c. Multiple DB channels + manual add
- /settings -> DB Channels -> add as many channels as you like (forward a message or send the ID). Files uploaded in ANY of them are auto-indexed.
  The `DB_CHANNEL` env channel is always included (posters are saved there).
- Manual add: /stories -> story -> **Add files (first -> last link)**. Send the first file's link (or forward it), then the last file's link,
  then the starting episode number (files are numbered in order) or `auto` (numbers are read from captions).

## 4d. Mini App (movie-app look)
Main keyboard -> **View All** opens it: latest-updates carousel, genre/status chips, poster grid, search.
Tap a poster -> sheet with name, description, details and episode ranges up to the latest. Tap a range -> files arrive in the bot PM
("Check your PM"). If it is opened outside the bot (or the user never started the bot) it redirects to the bot.
Main keyboard has no Next/Back; Back/Next appear only inside an opened story when it has more batch buttons than fit one page.

## 5. Commands (admins)
/settings  /addstory  /stories  /stats  /broadcast (reply)  /backup  /restore (reply to json)
/delep <story_id> <ep>  /addadmin <id>  /deladmin <id>  /cancel   (add/remove admin = owners only)

## 6. Ads (Monetag via Cloudflare Worker)
Deploy the `cloudflare` package first, then in the bot: /settings -> Ads -> set Worker URL, mode (off / timed / every)
and free hours. `SHARED_SECRET` must be identical in Render and in the Worker. Details are in the cloudflare README.

## Notes
- Join-request channels: a pending request counts as joined. When the user is accepted and later leaves, the request is
  forgotten and the channel shows again. (Declined requests are not visible to bots; turn on auto-approve to avoid this.)
- Button look for the whole bot is centralised in `utils/ui.py` -> `btn()`.
