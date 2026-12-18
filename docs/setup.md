# Setting up Inkling on a Raspberry Pi

This guide takes you from a fresh Pi to a working calendar. Until the Modos
board and the 10.3" panel arrive, Inkling runs in a **simulator window** on an
ordinary HDMI monitor that behaves like the e-ink screen (16 grays, slow
refreshes, a flash on full refresh). The Huion pen works the same way in both.

What you need now:

- Raspberry Pi 5 (4 GB or more) with Raspberry Pi OS (64-bit, Bookworm or newer)
- An HDMI monitor, keyboard and mouse for setup
- Huion Inspiroy 2 L (H1061P) and its pen, on USB
- A Google account, and optionally an Anthropic account for cloud handwriting help

A Pi 4 also works; on-device handwriting reading is slower there (expect about
1 second a line instead of a fraction of a second).

---

## 1. Install

Open a terminal on the Pi:

```bash
sudo apt update
sudo apt install -y git python3-venv python3-dev libsdl2-dev
git clone https://github.com/ronakshah97/inkling.git
cd inkling
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[all,local]"
inkling init        # writes ~/.config/inkling/config.toml
```

`[all]` covers the simulator, pen, Google sync and cloud recognition. `[local]`
adds the on-device handwriting model (PyTorch, about 1 GB to install). The model
itself (~250 MB) downloads the first time you convert writing, then works offline.

Open `~/.config/inkling/config.toml` and set at least your timezone:

```toml
timezone = "America/Denver"
week_start = "sunday"
```

Try it with no pen and no accounts yet:

```bash
inkling run --recognizer demo --no-sync
```

The mouse is the pen (left button writes, right button erases; arrow keys swipe
weeks or months; Esc quits). In demo mode you type what you wrote in the
terminal, so you can try the whole flow without the handwriting model.

## 2. Connect the Huion pen

Plug the tablet in. Let your user read input devices (log out and back in afterwards):

```bash
sudo usermod -aG input $USER
```

Check that Linux sees the pen. Hover over the tablet; you should see events:

```bash
sudo apt install -y evtest
sudo evtest      # pick the "Huion ... Pen" or "Tablet Monitor Pen" device
```

Then line the pen up with the screen:

```bash
inkling calibrate
```

Tap each of the four targets with the pen. The result is saved in
`~/.config/inkling/pen-calibration.json`. Re-run it whenever you move the
tablet relative to the screen (for example, once it is mounted behind the panel).

Run with the pen:

```bash
inkling run --input huion --no-sync
```

### Glass-on-tablet test (before the panel arrives)

To check that the pen reads through a screen, lay a 1–2 mm sheet of glass or
acrylic (a picture-frame glass works) on the tablet and write on it. Hover
should still register at that height. Also try it near the Pi and its power
supply, which can add jitter; keep the Pi and its cables at least a few
centimetres from the tablet's sensor edge.

## 3. Sign in to Google Calendar (once)

Google doesn't allow calendar access through the TV-style "enter a code" sign-in,
so you sign in once in a browser and the Pi keeps the permission.

1. Go to <https://console.cloud.google.com/>, create a project (for example
   "Inkling").
2. **APIs & Services → Library**: enable **Google Calendar API**.
3. **APIs & Services → OAuth consent screen**: choose *External*, fill in the
   app name and your email, and add yourself under **Test users**.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   application type **Desktop app**. Download the JSON.
5. Copy it to the Pi as `~/.config/inkling/google-client.json`.
6. On the Pi, with its desktop open:

   ```bash
   inkling google-login
   ```

   A browser opens; sign in and allow calendar access. The permission is saved
   to `~/.config/inkling/google-token.json` (readable only by you).

**Signing in over SSH** (no browser on the Pi): forward the sign-in port and
open the printed link on your computer:

```bash
ssh -L 8765:localhost:8765 pi@<pi-address>
inkling google-login --no-browser
```

Check it worked; this syncs once and lists your calendars:

```bash
inkling sync
```

Inkling shows events from every calendar and saves new events to your main one.
It checks Google every 5 minutes (`sync_minutes`) and right after you save.
While your Google Cloud app is in "Testing" mode, Google expires the sign-in
after 7 days. To avoid that, click **Publish app** on the consent screen page;
for your own use you don't need Google's review, you just click past an
"unverified app" warning when you sign in.

Never share or commit `google-client.json` or `google-token.json`.

## 4. Cloud handwriting help (optional)

On-device reading handles most lines. When it isn't sure, especially about
times, Inkling asks Claude to read the writing instead. To turn that on, sign
in on the Pi with the Anthropic CLI:

```bash
ant auth login        # or: export ANTHROPIC_API_KEY=... in the service file
```

Without it, Inkling uses the on-device result and you correct it on the review
screen. Set `recognizer = "local"` to never use the cloud, or `"cloud"` to
always use it.

## 5. Start on boot

Copy the service file and enable it for your user:

```bash
mkdir -p ~/.config/systemd/user
cp docs/inkling.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now inkling
loginctl enable-linger $USER      # keep it running without a login
journalctl --user -u inkling -f   # watch the logs
```

Edit the `ExecStart` line if your checkout isn't in `~/inkling`.

## 6. When the Modos board and panel arrive

The display sits behind one interface (`inkling/display/base.py`), so the
calendar code doesn't change. The Modos driver still has to be written and
tested on the real board; until then `--display modos` prints a notice.
After it's in, re-run `inkling calibrate` with the tablet mounted behind the panel.

---

## Try it on an iPad or other tablet

Inkling can show its screens in a tablet's web browser, with the pen
strokes sent back to the same recognizer, review screen and Google sync:

    inkling run --display web            # add --port 8090 to change the port

It prints a link such as `http://192.168.1.20:8080/?k=...`. Open it in
Safari on a tablet on the same Wi-Fi and write with the pen. The `k=` part
is a random key made each run; without it the page is refused. On Windows,
allow Python on private networks when the firewall asks.

## Useful commands

| Command | What it does |
| --- | --- |
| `inkling run` | Start the calendar (`--input huion`, `--no-sync`, `--recognizer demo`) |
| `inkling screens [folder]` | Save every screen as a PNG, with sample events |
| `inkling calibrate` | Line the pen up with the screen |
| `inkling google-login` | Sign in to Google Calendar |
| `inkling sync` | Sync once and list calendars |
| `inkling init` | Write an example config file |
| `python tools/eval_trocr.py --fonts <folder>` | Measure on-device handwriting reading |

Settings live in `~/.config/inkling/config.toml`; set `INKLING_HOME` to use a
different folder.
