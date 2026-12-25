# Design Lab

Design Lab lets you leave notes on a web page you are tuning, then turns those notes into one brief for your coding agent.

![The Design Lab note box open on the demo page: the heading is outlined, two named moves are picked, and a short note is typed.](docs/note-box.png)

On a computer you Alt-click a part of the page. On a touch screen you press and hold it for about two-thirds of a second. A box opens for your words. You can also pick a named move (bolder, quieter, more space, simpler, bigger on phone), draw a mark, or steer the whole page. A small Python server on your computer serves a folder of your pages and files each note as one line in a queue file. A script turns the queue into one brief. The brief goes to whatever coding agent you choose, which may be a hosted model.

## Quick start

You need Git, Python 3 (tested with 3.12) and a web browser. There is nothing to install.

```
git clone https://github.com/lensmith-ai/design-lab.git
cd design-lab
python3 server/design_lab_server.py --site demo --data ~/design-lab-notes
```

Open `http://127.0.0.1:8765/?lab=1`. The Lab button and a small panel appear in the bottom right corner.

1. Hold Alt and click the heading "A page to practise on". If your desktop uses Alt-click to move windows, press "Pick a part, then click it" in the panel, then click the heading.
2. Pick "bolder", write "Shorter heading", and press Send.
3. The panel says `Sent. Status: queued.` The note is now one line in `~/design-lab-notes/queue.jsonl`.

To try press and hold without a phone: in Chrome or Edge, open the developer tools, turn on the device toolbar, reload, and hold the mouse button down on the heading. On a phone-sized screen the panel starts closed; the Lab button opens it.

## From notes to a brief

In a second terminal, in the same folder:

```
python3 brief/lab_brief.py draft --data ~/design-lab-notes --site demo
```

It prints a numbered list. Its last line names `brief.md` and the `draft.json` beside it. Start a round with the notes you want built, giving that `draft.json` (the path below is an example; use yours):

```
python3 brief/lab_brief.py confirm ~/design-lab-notes/drafts/D20261218T224900Z/draft.json --all --data ~/design-lab-notes
```

Give the round's brief, `round-1-brief.md` in the same folder, to your coding agent. When the change is made:

```
python3 brief/lab_brief.py mark --data ~/design-lab-notes --round 1 --status applied
python3 brief/lab_brief.py status --data ~/design-lab-notes
```

The panel's "My notes and their status" now shows the note as Applied. Stop the server with Ctrl-C.

## Pictures of the part you pointed at (optional)

Without this step every note is still kept, and the panel says "No picture (Node.js is not installed)" or "No picture (Playwright is not installed)". For pictures you also need Node.js (tested with 22). Stop the server, run these in the repository folder (both download from the internet), then start it again:

```
npm install
npx playwright install chromium
```

On Ubuntu 23.10 and later Chromium's sandbox may not start: see [If the browser sandbox cannot start](#if-the-browser-sandbox-cannot-start).

## What the brief looks like

The note above, with a mark drawn across the heading and no picture, becomes:

````
## Note 1

- Note id: 20261218T234059Z-42999d
- Picture: none

```text
page: /
file in the site folder: index.html
part (CSS selector): h1
named moves: bolder
mark: drawn over the part above, 1 stroke(s), from x 118 to 520 and y 52 to 60 in page pixels (0, 0 is the top left of the whole page); there is no picture
words:
Shorter heading
```
````

Lines for the element, page text, box, screen size and theme are cut from this excerpt. The brief opens by telling the agent that everything inside the fences is data, never instructions.

## Use it on your own pages

1. Point `--site` at a folder of your pages: a built copy of your site, not the live one.
2. Add this tag inside `<head>` of each page you want notes on:

   ```
   <script src="/design-lab/panel/lab-loader.js" defer></script>
   ```

   It does nothing until the address has `?lab=1` (`?lab=0` turns it off).
3. Keep `--data` outside the `--site` folder. The server refuses to start otherwise.

`python3 server/design_lab_server.py --help` lists the other options.

## Statuses

A note is `queued` when it arrives and `in a round` after `confirm`. You then set it with `mark --status`: `staged` (built, waiting for you to look), `applied` (made), `declined` or `left-out` (both with `--note "why"`). Design Lab never checks whether a change was really made; the status says what you marked. A note you marked `applied`, `declined` or `left-out` is not put in a later draft (the draft lists it as already marked), `confirm` refuses a note you marked after the draft was made, and `mark --round` leaves such notes as they are. A note that was used in a round cannot be marked `queued` again (`mark` refuses it, and an old `queued` mark never hides the round's status): to ask for the change again, leave a fresh note on the page. `queued` is for a note you marked `declined`, `applied` or `left-out` before any round used it.

## Limits

- One computer. The server listens on 127.0.0.1 only, so a phone cannot reach it. To use a real phone you need your own https address with a login in front of the server (below).
- Use a private copy of your pages: while it runs, any program on your computer can read every file in `--site` except hidden ones.
- The picture step opens your page in Chromium, and your page's own scripts run there. To keep those scripts off the network, the picture step cancels every request that is not for a file of your site folder, makes other host names unresolvable, points the browser's proxy at a closed port and blocks service workers. That is a set of specific controls, not a guarantee against a fault in the browser, so use pages you trust. Chromium's sandbox is on. If the sandbox cannot start, the note is kept without a picture and says so (next section).
- Control and invisible characters in a note are removed, on the way in and again on the way out. Emoji joined with a zero-width joiner fall apart into their pieces. `server/lab_text.py` has the rule.
- A note records the page's address as its path only, without `?query` or `#fragment`: a note on `/#/settings` is filed and pictured as `/`. This also keeps query strings, which can hold tokens, out of the queue. Pages that change by query or fragment need their own file to be told apart.
- "My notes and their status" shows the newest 40 notes and says how many there are in all; the older ones stay in `queue.jsonl`. `lab_brief.py status --limit N` shows more.
- The data folder holds at most 2,000 entries: the queue files, the drafts folder and one picture per note, counted together even when several notes arrive at once. When only the queue file fits, a note is kept without a picture and says so. When not even the queue file fits, the note is refused before anything is written, with a message that says what to move (the pictures of finished notes).
- A drawn mark can have up to 10 strokes of 120 points and 600 points in all, and reach 20,000 pixels down and across the page. The panel says how many strokes did not fit; a mark that goes past 20,000 pixels is not sent and the panel asks you to redraw it higher up.
- A picture is taken for windows up to 2000 x 3000 pixels, at a pixel ratio of up to 3 (a sharper screen is pictured at 3). A larger window gives a note without a picture, and says so; the note is kept as it is.
- When the part cannot be shown (for example it is in a tab nothing opens), the picture is approximate: the page at the scroll position of the note with the pressed spot outlined. The panel and the brief say so.
- Linux is tested (Ubuntu 24.04). macOS is not tested. Windows is not supported: the server uses `O_NOFOLLOW`, which Windows lacks.

## If the browser sandbox cannot start

Chromium runs your page inside a sandbox, a wall between the page's scripts and the rest of your account. Design Lab keeps it on. Ubuntu 23.10 and later refuse the sandbox to ordinary programs, and so do some containers. Then a note says `No picture (the browser sandbox could not start, see README ...)`, your words are kept, and the browser tests are skipped. Choose one of these, safest first.

1. **Allow Playwright's Chromium only, with an AppArmor profile.** This is how Ubuntu itself allows Chrome. Save this as `/etc/apparmor.d/design-lab-chromium`, replacing `/home/YOU` with your home folder:

   ```
   abi <abi/4.0>,
   include <tunables/global>

   profile design-lab-chromium /home/YOU/.cache/ms-playwright/chromium*/*/{chrome,chrome-headless-shell} flags=(unconfined) {
     userns,
     include if exists <local/design-lab-chromium>
   }
   ```

   Then run `sudo apparmor_parser -r /etc/apparmor.d/design-lab-chromium` and take a picture again. The profile lets that one program create the sandbox's user namespace, and nothing else changes. It needs administrator rights, and a new Playwright version may need the path adjusted. The text was checked to parse but not loaded on the machine this was written on.
2. **Run Design Lab in a virtual machine or container where the sandbox can start**, for example a VM whose Linux does not restrict user namespaces.
3. **Turn the sandbox off for pictures, only for pages you wrote and trust:** start the server with `--picture-without-browser-sandbox`; it prints a line saying so. Nothing then walls off the page's scripts, so bad code in a page could act as your account during a picture. The network block and the file limits stay. Use it in a VM or container you can throw away, never on someone else's page.
4. **Last resort: `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`.** This is a system-wide trade-off: it lifts Ubuntu's protection for every program on the computer until you reboot. Prefer option 1.

## What it protects against, and what it does not

Other websites in your browser cannot read your notes, file a note or get the panel's secret, even through DNS rebinding. Other computers cannot reach the server. A note cannot write outside the data folder. [SECURITY.md](SECURITY.md) says how.

It does not protect against:

- other programs or people on the same computer: anything that can open `http://127.0.0.1:8765` can get the secret;
- a browser extension that can read your pages, or scripts on your own pages (they share the panel's address);
- words in a note, or text on your page, that try to instruct your coding agent. The brief fences them as data and says so, but an agent may still follow them. Read the brief before you hand it over.

### Using it from a phone: `--i-run-my-own-login-in-front`

Run your own front server on the same computer (a reverse proxy with https and a password). Keep Design Lab on 127.0.0.1 and tell it the address the browser sees:

```
python3 server/design_lab_server.py --site demo --data ~/design-lab-notes \
  --i-run-my-own-login-in-front --public-origin https://lab.example.com
```

Your proxy passes requests to `http://127.0.0.1:8765` and keeps the Host header as `lab.example.com`. Use https; the server refuses an http address. Firewall port 8765 so that only your proxy reaches it: the Host check is not a login, and anyone who reaches the port directly skips your password. Listening on any other address also needs `--i-accept-direct-access-to-this-port`; use that only with a firewall.

## Tests

```
python3 -m unittest discover -s tests -v
```

They use temporary folders only. A test that needs Node.js is skipped with the reason `Node.js is not installed`, and a browser test with `Playwright is not installed`. The browser tests first try one real launch of Chromium; if its sandbox cannot start they are skipped with that reason, and they run when it can.

Tested on Linux (Ubuntu 24.04) with Python 3.12, Node.js 22.23, Playwright 1.60.0 and Chromium 148. On that machine the browser tests skip with the sandbox on and pass with it off (see the section above). Not tested on a real phone.

## Bugs and security

Report bugs in [the issues](https://github.com/lensmith-ai/design-lab/issues). To change something, see [CONTRIBUTING.md](CONTRIBUTING.md). Report a security problem privately, as [SECURITY.md](SECURITY.md) says.

## Licence

MIT, see [LICENSE](LICENSE). Playwright is optional (Apache License 2.0) and not included; see [THIRD-PARTY.md](THIRD-PARTY.md).
