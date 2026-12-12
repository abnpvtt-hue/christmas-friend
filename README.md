# 🎄 Christmas 2026 @Dortmund (Secret Santa)

A tiny app that runs on your computer. Friends open it on their phones by scanning a QR code.

## Run it

You need **Python 3.8 or newer** ([python.org](https://www.python.org/downloads/), on Windows tick "Add Python to PATH" while installing).

**Windows:** double-click `start-windows.bat`
**Mac / Linux:** open a terminal in this folder and run `sh start.sh`

Or by hand, in this folder:

```
pip install -r requirements.txt
python santa.py
```

A QR code appears in the window. Friends scan it with their phone camera (they must be on the **same Wi-Fi** as your computer). Keep the window open during the party; press Ctrl+C to stop.

On **your computer**, open http://localhost:8000 to get the **🔑 Host** tile (big QR code, start/reset the draw, remove people). Phones never see the Host tile.

## How to play

1. **People tile:** everyone adds themselves (photo, name, a few words about what they like). You can also add everyone yourself on the computer.
2. **Host tile:** when everyone is in, press **Start the draw** (needs at least 3 people).
3. **Christmas friend tile:** each person taps *their own* name, types their secret PIN, taps the gift 🎁, and sees who they're buying for: photo, name and description. Budget €10 – €15.

- Everyone picks a **secret PIN** (4 to 8 digits) when they join. Without it, nobody can draw as someone else or peek at their result. The same PIN shows your result again later, on any phone.
- PINs are stored scrambled (hashed), so not even the host can read them. After 5 wrong tries a name is locked.
- Forgot your PIN or got locked? The host presses **Reset PIN** next to your name in Host, and you choose a new PIN the next time you tap your name. This never shows the host who you drew.
- If you add a friend for them, let them type their own PIN.
- Nobody gets themselves, and everybody is picked exactly once. Pairs are secret: even the host can't see them.
- **Reset the draw** throws away all pairs (for example, to add a late friend), and everyone draws again with the same PINs.

## Put it online (no Claude account, no same Wi-Fi needed)

This uses **GitHub** to hold the code and **PythonAnywhere** (free) to run it at `https://YOURNAME.pythonanywhere.com`. Friends just open that link or scan the QR code in Host, from anywhere.

**1. Put the code on GitHub**
- Sign in at [github.com](https://github.com), click **+** (top right) > **New repository**, name it `christmas-friend`, choose **Public**, click **Create repository**.
- On the new page click **uploading an existing file**, drag in everything from this folder (`santa.py`, `requirements.txt`, `README.md`, `.gitignore`, `start.sh`, `start-windows.bat` and the `static` folder), then **Commit changes**.

**2. Create a free PythonAnywhere account**
- Sign up for the free *Beginner* plan at [pythonanywhere.com](https://www.pythonanywhere.com). Your username becomes your web address.

**3. Copy the code there**
- Go to **Consoles** > **Bash** and type (put your GitHub username in):
  ```
  git clone https://github.com/YOUR-GITHUB-NAME/christmas-friend.git
  pip install --user segno
  ```

**4. Create the web app**
- Go to the **Web** tab > **Add a new web app** > **Next** > **Manual configuration** > pick the newest Python > **Next**.
- On the Web tab, click the link next to **WSGI configuration file**. Delete everything in it and paste this, changing `YOURNAME` and the PIN:
  ```python
  import os, sys
  sys.path.insert(0, '/home/YOURNAME/christmas-friend')
  os.environ['HOST_PIN'] = '2468'   # your secret host PIN, change it!
  from santa import application
  ```
- Click **Save**, go back to the **Web** tab and press the big green **Reload** button. Also switch **Force HTTPS** on.

**5. Play**
- Open `https://YOURNAME.pythonanywhere.com`, tap the **Host** tile and type your PIN. You now get the QR code and the Start/Reset buttons. Friends never need the PIN.

Notes: the free plan runs one web app and asks you to click **Run until 1 month from today** on the Web tab once a month to keep it alive, which is plenty for one Christmas. Keep one worker (the free plan's default), because the app keeps the draw in memory. To start fresh next year, delete `data.json` and the `photos` folder in the **Files** tab, then Reload.

## Good to know

- **Moving wish cards (Wish cards tile):** pick an animated scene (snowy night, Santa's sleigh, glowing tree, candy cane Santa, gift rain, snow globe), a German greeting such as *Frohe Weihnachten!*, who it's for, your name (or leave it empty to stay "Your Secret Santa"), an optional picture, and a wish of up to 200 words. Cards for everyone appear on the wall; a card for one person opens only with their PIN under **Open my cards**. The host can delete cards from the wall.

- **Countdown:** a story-style welcome counts down to **20 December, 00:00 (Dortmund time)**. People can join and the host can start the draw any time, but nobody can see their Christmas friend before then. Tap **⏳ Countdown** at the top to watch the welcome again.
- Change the reveal date in the WSGI file with `os.environ['OPEN_AT'] = '2026-12-20T00:00:00+01:00'`, or turn the lock off with `os.environ['OPEN_AT'] = 'off'` (locally: `OPEN_AT=off python santa.py`).

- Everything is saved in `data.json` and the `photos` folder, so you can stop and restart without losing anything. Delete both to start a fresh year.
- Change the budget or port: `BUDGET="€20" PORT=8080 python santa.py` (Windows: `set BUDGET=€20` first).
- Phone can't open the page? Check it's on the same Wi-Fi (not mobile data or a guest network), and allow Python through the firewall if Windows asks.

## 🎉 Party and ❓ Quiz

- **Party**: everyone sees the party title, date, time, place and notes. The host fills them in under Party.
- **Quiz**: questions about Christmas in Germany, Christmas in India and the birth of Jesus (Bible). Kerala and Bible questions are in Malayalam. Each player gets a random 20 of the 100 questions in the QUIZ list in santa.py. The top scorer wins a gift. Each person plays once with their PIN; the score goes on the leaderboard. The host can reset the quiz in Host.
- **Gift ideas**: a list of gender-neutral gifts that usually cost €10–€15 (socks, chocolate, games, candles, power bank and more). Open it from the Gift ideas tile or the button under the budget.
- **When things open**: joining, Party and Gift ideas are open now. Christmas friend opens on 20 December (OPEN_AT). Wish cards open on 25 December 00:00 (CARDS_AT, "off" = always open). The quiz opens when the host taps **Open the quiz now** in Host. Locked parts show a 🔒 and the server refuses them too; the host can always use everything.
