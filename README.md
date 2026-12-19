# DeskRTC

**Reach your Linux desktop from your phone, through a web page.**

The PC streams its screen over WebRTC and takes back the pointer, the clicks, the wheel and the keyboard. The phone needs a browser and nothing else — no application to install, no port to open, no account anywhere.

It was built for **troubleshooting**: the machine at home that needs one command typed into it, seen from wherever you are. Not for a day of work.

> **This was written for one person, one machine and one need.** The choices in it are mine, the target below is my desktop, and the keyboard tables were generated for my layout. It is published because it may be useful, not because it is general: **take what you want and adapt it.** Nothing here pretends to cover a case it never met.

---

## What it needs

**On the PC**, a Wayland session of **KDE Plasma 6**. Nothing else is supported, and the reasons are not cosmetic:

| Piece | Why it is required |
|---|---|
| Wayland + the XDG desktop portal | The screen is captured through `org.freedesktop.portal.ScreenCast`, and the input goes back through `RemoteDesktop`. There is no X11 path |
| `xdg-desktop-portal-kde` | The authorisation is remembered by a token whose rules are the KDE backend's |
| PipeWire | Carries the frames out of the portal |
| GStreamer, with `x264` or VA-API | Encodes them |
| Klipper (part of Plasma) | Only for the clipboard button. Everything else works without it |
| Python 3.14 | What `pyproject.toml` requires. With `python3-gi`, `aiohttp` and `dbus-fast` |

Verified on Ubuntu 26.04, Plasma 6.6.5, PipeWire 1.6.2, GStreamer 1.28.2, Python 3.14. Other distributions with the same pieces should work; nobody has checked.

**On the phone or the other computer**, any browser with WebRTC. Used daily on Chrome and Firefox for Android.

**One keyboard layout.** The tables that turn a character into a keystroke are **generated** from the layout of the PC, and the generated file in this repository was produced for `us(altgr-intl)`. On a different layout, run `tools/build_layout_table.py` again — it reads `/etc/default/keyboard` and rewrites `src/deskrtc/layout.py`.

**One screen.** The portal returns one stream and the code takes it. On a PC with several screens, the one you pick in the authorisation dialog is the one you get, and the others are never seen. To change it, delete `~/.local/state/deskrtc/restore_token_v3` so the dialog comes back.

**The video keeps the shape of that screen.** It is not fitted into a frame chosen in advance: an ultrawide arrives ultrawide, and a 4:3 arrives 4:3, with no black bars encoded. The only thing set in advance is a **ceiling on the height**, `DESKRTC_MAX_HEIGHT`, 1080 by default — and a screen already under it is sent untouched, because enlarging it would cost pixels to encode and return no detail.

**One client at a time**, and that is deliberate — see [Using the page](#it-reconnects-by-itself).

---

## Install

The commands below are for **Ubuntu 26.04 LTS**, which is what this runs on. Any Debian derivative takes the same package names; elsewhere, the pieces are the same and their names are not.

```bash
sudo apt install python3-gi gir1.2-glib-2.0 gir1.2-gstreamer-1.0 \
  gir1.2-gst-plugins-base-1.0 gir1.2-gst-plugins-bad-1.0 \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly \
  gstreamer1.0-nice gstreamer1.0-pipewire

uv venv --system-site-packages
cp .env.example .env
```

**`--system-site-packages` is not optional**, and `uv` cannot supply it by itself: PyGObject and GStreamer come from `apt` — the portal and PipeWire are reached through them — and the environment has to be allowed to see them. That option exists on `uv venv` alone. Everything after this line is `uv`'s job.

### The password

`.env` **never** holds the password, only its scrypt digest:

```bash
./bin/deskrtc.py hash-password
```

It asks twice, shows nothing, and prints one line to paste into `.env`:

```
DESKRTC_PASSWORD_HASH=scrypt$15$8$1$…$…
```

Ten characters minimum. The command writes to no file and the password never reaches the command line, so neither the shell history nor the process list sees it.

### Run it

By hand, which is all you need to try it:

```bash
./bin/deskrtc.py
```

That script carries `#!/usr/bin/env -S uv run`: `uv` resolves the dependencies of the project, installs whatever is missing, and runs it. Nothing to activate, nothing to install by hand. **Run it from the repository** — `uv` looks for the project from the working directory, not from the location of the script.

It stays in the foreground and logs to the terminal. `Ctrl`+`C` stops it. Nothing else is required — **systemd is a convenience, not a dependency.**

To have it start with the graphical session instead:

```bash
systemctl --user enable --now "$PWD/deskrtc.service"
journalctl --user -u deskrtc -f
```

**An absolute path, not a copy**: the installed unit is then a symlink into the checkout, so the file under version control cannot drift from it. The unit is `WantedBy=graphical-session.target`, so it starts and stops with the session.

Before enabling, `systemctl --user show-environment` must already carry `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR` and `DBUS_SESSION_BUS_ADDRESS` — the wake of the screen needs all three. If it does not, `systemctl --user import-environment` them from the graphical session. `QT_QPA_PLATFORM=wayland` never comes from there; the unit sets it itself, because `kscreen-doctor` is a Qt application that tries `xcb` and aborts without it.

The two ways cannot run together: whichever starts second finds port 8080 taken.

### The first connection

Open <http://localhost:8080> and give the password. **This first time only**, two KDE windows appear on the screen of the PC: the choice of the screen to share, then a "Remote Control" request for the screen **and** the input devices.

**Tick "Allow restoring on future sessions" wherever it is offered.** That box is what makes every later connection silent: the portal then answers in 0.01 s with no window, and nobody has to be in front of the PC. Depending on the version of KDE it may appear on only one of the two windows, which is expected — the portal refuses to be asked for persistence on the screen share of a remote-control session, so it is asked on the devices, and that covers both.

A **new client** — another phone, a laptop — shows nothing at all. The token belongs to the application on the PC, not to who connects.

---

## Using the page

### Look around

The **video** zooms and pans. The page itself never moves.

| Gesture | Effect |
|---|---|
| One finger, or a drag with the mouse | Pans the image |
| Two-finger pinch | Zooms, centred between the fingers |
| Wheel | Zooms, centred under the cursor |
| Flick with one finger | The image goes on and slows down |

From **1×** — the whole screen — to **8×**. At 1× there is nothing outside, so nothing pans.

### The floating bar

Four round icons, movable and remembered by the browser:

| | |
|---|---|
| **≡** | Opens the panel. It is also the **only** icon that drags the bar |
| **↖** | The mouse mode |
| **⌨** | The keyboard |
| **⧉** | Brings the clipboard of the PC |

### Drive the pointer — the **↖** icon

**Off at every page load**, always. The page never takes control of a remote machine without a gesture.

| | Mode off | Mode on |
|---|---|---|
| Mouse moved | nothing | **moves the pointer of the PC**, no button held |
| Mouse dragged | pans the image | moves the pointer, like a hover |
| One finger | pans the image | **moves the pointer**, after 16 px |
| Tap | nothing | **left click** |
| Press and hold | nothing | **right click**, after 500 ms |
| Tap, then press and drag | pans the image | **drag**, left button down |
| Pinch, two fingers | zoom and pan | unchanged |
| Wheel | zoom | **scrolls the PC** |
| Three fingers | nothing | **scrolls the PC**, with inertia |

While it is on, your own cursor disappears over the video: the one of the PC is already in the image, and two would contradict each other.

**Reaching the rest of the desktop when zoomed in**: bring the pointer against an edge and the image pans at a constant speed for as long as it stays there. It stops at the edge of the desktop, at the lift of the finger, or when the mouse leaves the video.

That pan pushes the pointer to the *real* edge of the desktop, so **an action bound to a screen edge or a corner fires from the page, without a click** — the overview, a desktop grid, whatever you have set. That is expected: the pointer really goes there. The list is in *System Settings → Workspace Behavior → Screen Edges*.

### Type — the **⌨** icon

A floating window opens on the text alone: a box, two icons, and a low strip. The caret is already in the box.

**Text is composed, then sent.** It does not go through as you type. Tap the **➤** and the whole line is typed on the PC at about six milliseconds a character; the box empties itself once the PC confirms. The **✕** clears it.

**It moves.** Drag it by the `⠿ Move` button of the strip, by its padding, by the gaps between rows, or by the empty middle of the arrow square. Its place is remembered.

**What you have not sent is kept on the device**, in the local storage of the browser, until it leaves or you clear it. A reconnection, a reload, a phone that restarts, and the line is still there.

**`Show more` opens the keys**, in five groups and five colours:

```
 Ctrl     Home    ↑     PgUp      Esc
 Alt      ←             →         Tab
 Shift    End     ↓     PgDn      ⏎
 Super    Ins    Del     ⌫
```

then `F1`–`F12`, and — while at least one modifier is armed — the letters, the digits and the punctuation.

**The modifiers are sticky, and they hold nothing on the PC.** Tap `Ctrl`: it lights up and the character keypad appears. Tap `A`: `Ctrl`+`A` goes, and the light goes out by itself. Nothing is ever left down over there, because nothing is ever held: a chord is one message, pressed and released.

`Ctrl`+`Alt`+`Del` is three taps. It is not refused.

**The `Password` button** turns the box into a password field: what you type is hidden, and — unlike the ordinary box — **it is never written to the device**. The eye beside it shows what you are typing. Leaving the mode drops the content, on purpose: a secret must not land in the box that persists.

#### What the keyboard cannot do yet

- **No key repeats.** Holding `⌫` deletes one character, not a run of them. Every key is one message, pressed and released, so a repeat means tapping again.
- **No emoji.** Anything the layout of the PC does not hold is counted and reported, never guessed — an emoji, a Greek letter. The line under the box says how many characters did not go.

### Bring the clipboard of the PC — the **⧉** icon

One tap. The keyboard window opens, and the text is there **and selected**. The banner says which of two things happened:

- *Copied to the clipboard* — the browser took it, and it is ready to paste anywhere on the device;
- *Read, N characters* — the browser refused, and only the box has it. Use the copy function of your device on the selection.

The other direction needs no button: paste into the box and send it.

Text only, 64 KiB at most, and nothing is sent if it is larger — half a command pasted into a terminal is worse than no command.

### The panel — the **≡** icon

It reads in three blocks.

**The display**: the zoom level, the visible area in pixels of the desktop, and **Fit** to go back to the whole screen.

**How the tool looks**: `System` / `Dark` / `Light`, remembered per device — "System" follows a phone that turns dark at nightfall — and **⛶ Full screen**, which takes the address bar of the browser out of the way.

**What the panel opens**, three exclusive fold-outs:

- **Info** — connection and ICE states, frames per second, bitrate, resolution, decoded and dropped frames, jitter buffer, the ICE path really used, the negotiated codec, and the H.264 profiles this browser can receive. It only queries WebRTC while it is open, and never in a background tab.
- **Log** — the last thirty events, most recent first. It fills up even when closed.
- **Settings** — six sliders, remembered per device. First, **Quality**: a step is a bitrate ceiling and a frame rate ceiling together, from 1 Mbit/s · 10 fps to 12 Mbit/s · 30 fps, applied live by the PC. Then the speed and the width of the edge pan, the inertia of the touch pan, and the speed and inertia of the three-finger scroll.

And **Log out**, under a rule of its own so a thumb does not find it by accident.

### It reconnects by itself

A phone that puts the tab aside loses the link. Bring it back and the page reconnects on its own, **on the same zoom and the same framing**, with the last frame still on the screen the whole time. It also retries while the tab is open — one second, then two, four, eight, then every fifteen.

It stops trying when retrying would be wrong: the sharing was stopped by hand, the PC refused, or **another client took the session**.

**One client at a time, and the last one wins.** That is a choice, not a limit of the plumbing: connect from a second device and the first is disconnected and told so. It is what you want when you left a session open on the phone and sit down at a laptop — no session to go and close first.

### Report a problem

A tap on the **Log** copies everything — a `DeskRTC <version> — <browser>` header, then the events oldest first. There is no console on a phone; this is the way.

Over `http://` on a local network there is no clipboard at all, the browser reserves it for secure contexts. The block is selected instead, and the copy function of the device takes it from there.

### Check which version is served

The first line of **Info** is the version of the web files, and the server logs the same one at startup. If the two differ, a cache is serving an out-of-date page.

Script URLs carry the digest of their content (`app.js?v=3b2c0145`), so a fix reaches the browser without purging anything, and without restarting the server.

---

## Remote access

The server listens on `127.0.0.1` only. Getting to it from outside is not its job, and no port is opened.

What is used here is a **Cloudflare tunnel** pointing at `http://localhost:8080`. Any equivalent does the same work — a reverse proxy with TLS, a VPN, `ssh -L`. Whatever carries it, it must be **HTTPS**: the clipboard of the browser, and several other things the page uses, exist only in a secure context.

**The tunnel carries the page and the signalling, not the video.** The stream is a direct WebRTC connection between the browser and the PC, and from a mobile network the two can rarely reach each other: the PC is behind a home router and the phone behind a carrier NAT. A **TURN relay** is then the only path, and that is a separate service to arrange — here, Cloudflare's, with `CF_TURN_KEY_ID` and `CF_TURN_API_TOKEN` in `.env`. Without one, it works on the same Wi-Fi and fails on 5G.

---

## Configuration

One variable is **mandatory** in `.env`:

- `DESKRTC_PASSWORD_HASH` — the scrypt digest. Absent or malformed, the server stops and says which command produces it.

The ones worth knowing:

| Variable | Default | What it does |
|---|---|---|
| `DESKRTC_SESSION_HOURS` | `8` | Lifetime of the session cookie |
| `DESKRTC_QP` | `20` | x264 constant quality. Lower is sharper and heavier |
| `DESKRTC_BITRATE` | `4000` | Average ceiling in kbit/s of the default profile. Above it, frames are skipped, never blurred. The Quality slider changes it live, and the phone sends its remembered profile at every connection |
| `DESKRTC_MAX_FPS` | `15` | Frame ceiling of the default profile. This is troubleshooting, not a game. The Quality slider changes it live, up to 30 |
| `DESKRTC_MAX_HEIGHT` | `1080` | Ceiling on the height of the video, never a size. The stream keeps the shape of the screen, and a smaller screen is sent as it is. **The higher this goes, the heavier the stream** — a big screen at full detail is a lot of pixels, and WebRTC will feel it before you do |
| `DESKRTC_REPEAT_MS` | `250` | Sends the last frame again after a silence. Phones display a frame only when the next one arrives; `0` disables it |
| `DESKRTC_INPUT` | `1` | `0` stops the server **asking** the portal for the input devices at all. Not a filter — the rights are not claimed |
| `DESKRTC_WAKE_SCREEN` | `1` | Wakes the screen when a session opens and inhibits sleep while it lasts. `0` disables both |
| `DESKRTC_LOG` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `CF_TURN_KEY_ID`, `CF_TURN_API_TOKEN` | empty | Credentials of the TURN relay. Empty means no relay, and no connection from a mobile network |

Booleans accept `0/1` and `true/false`, any case. Anything else stops the server rather than guessing.

The rest — `DESKRTC_HOST`, `DESKRTC_PORT`, `DESKRTC_ENCODER`, the timeouts, the token paths, `DESKRTC_STUN` — is in `src/deskrtc/config.py`, which is the reference.

---

## What you should know before you trust it

- **The screen of the PC lights up by itself.** A session runs `kscreen-doctor --dpms on` and then inhibits sleep. Without it KDE composes black and the stream shows black.
- **A locked screen stays locked.** The wake lights the screen, it does not unlock it: you get the lock screen — and the keyboard of the page can type the password into it.
- **The password of the page is its only lock.** The login form is the only page served without a cookie, and the WebSocket is refused before any session opens. A failed attempt costs one second, serialised for the whole server; a correct one never waits.
- **The server does not know that password**, only its scrypt digest. A `.env` read by somebody else does not give access.
- **Restarting the server logs everybody out.** The key that signs the cookies is drawn at random at every start and never saved.
- **The icons of the bar are switches in your browser, not locks on the PC.** `↖` and `⌨` decide how *the page* reads your gestures. The server never looks at them: it carries out any move, click, scroll or keystroke that arrives with a valid session cookie, and somebody holding that cookie can send those messages without opening the page at all. The icons are there for you, not against anyone. **The lock is the password**, and if you want the PC to refuse input outright it is `DESKRTC_INPUT=0` — the server then never even asks the portal for the right to inject, and the session goes back to being a screen share.
- **Anything typed in the ordinary box is stored on the device**, in clear, until it is sent or cleared. The `Password` box is the one that is not.

---

## Development

```bash
uv run pytest
```

One command covers everything: the Python suite, and the JavaScript one in a subprocess, skipped cleanly when `node` is absent. Part of it renders the page in headless Chrome and measures it — a style sheet is the only thing that can answer some questions, and three real defects came from there.

The JavaScript suite alone is `node --test 'tests/web/**/*.test.mjs'`. No npm dependency and no `package.json`: it is the built-in runner of Node, and the glob is expanded by Node itself. `node --test tests/web` fails — it takes the directory for a module.

---

## License

MIT. See [`LICENSE`](LICENSE).
