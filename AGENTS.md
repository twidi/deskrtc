# Working rules for agents on DeskRTC

## 1. What this is

A Linux desktop reached from a phone, through a web page: the PC streams its
screen over WebRTC and takes back the pointer, the clicks, the wheel and the
keyboard. Wayland and KDE Plasma 6 only — the capture is the XDG portal, the
input goes back through it, and there is no X11 path.

Python and `aiohttp` on the PC, plain ES modules in the browser, no framework
and no build step.

**If you are a Codex agent, read `AGENTS.local.md` as well.** It is not in the
repository and it carries the rules of the machine you are on.

## 2. Running the server

`deskrtc.service` is a systemd user unit. Where it is enabled:

```bash
systemctl --user restart deskrtc     # after any change to the code
journalctl --user -u deskrtc -f
```

Where it is not, `./bin/deskrtc.py` does the same work: its shebang is
`uv run`, so the dependencies install themselves. Run it from the repository. **Never start a second one**: the port is taken, the new one dies, and
the one you meant to replace is still serving the old code.

## 3. Development

### Reviews

**A review that reports anything is never the last one.** Fix what it found,
then run another one, on the **whole** scope of the branch, with a prompt that
does not mention the previous findings. Loop until a review comes back empty.
Never steer a reviewer towards approval.

Give every review a **closed severity scope**. Report only:

1. a behaviour defect — the code does something other than what the design
   says, or it crashes, loops, leaks, or regresses;
2. a security hole reachable from the WebSocket by an authenticated but
   hostile client;
3. a comment or a document that states the **opposite** of what the code
   does, badly enough to cause a wrong operational decision.

Exclude explicitly: an approximate number in a comment, a constant no test
pins, a test name that could be better, missing coverage without a
demonstrated defect, style, readability, a possible improvement.

Ask for an **exhaustiveness contract**: walk `git diff main..<branch> --stat`
file by file, and end on a coverage table, one row per file, a file not opened
declared as such. Say that **an empty report is the expected answer** when the
code is sound, and encourage **mutation testing** — change a line, run the
suite, restore.

### Tests

```bash
uv run pytest tests/ -q                       # about 70 s
node --test 'tests/web/**/*.test.mjs'
```

Count them. Both must report the **same numbers** as before your change,
unless you added tests on purpose: a test silently dropped or skipped passes
unnoticed otherwise.

Part of the Python suite renders the page in headless Chrome. It is the only
thing that can catch a style sheet, and it has caught three real defects.

**Six couplings of the web side break in silence, and no test covers them**:
the DOM ids across `index.html`, the two JavaScript files and the two test
harnesses; the importmap keys against the `import` specifiers; `WEB_MODULES`
against the files on disk; the `localStorage` keys; the WebSocket message
types on both sides; and the login form field name.

## 4. Never, without asking first

- **Read or print `.env`.** It holds a real TURN key and a password digest.
- **Open a portal session without a valid token.** A dialog appears on the
  screen of the PC, and somebody has to be in front of it.
- **Run `kscreen-doctor --dpms off`**, or change any KDE setting. Reading is
  fine.
- **Restart the server while somebody is using it.**
