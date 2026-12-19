# Security

## Reporting a problem

Please report a security problem privately, through GitHub's private vulnerability reporting: open this repository's **Security** tab and choose **Report a vulnerability**. Do not open a public issue for it. If the tab has no such button, open an issue that asks for a private contact, with no details in it.

Say what you did, what happened, and which version (commit) you used.

## How the server is protected

- It listens on 127.0.0.1 only. `--i-run-my-own-login-in-front` with an https `--public-origin` lets your own front server reach it. Any other listening address also needs `--i-accept-direct-access-to-this-port`, because the port then skips your front server's login.
- At start it makes a random secret of 32 bytes. The secret is kept in memory only, never in the queue, a file or the log. It is handed out by `GET /design-lab/session` only to a request that:
  - names this server in its Host header;
  - carries this server's Origin, or none;
  - carries Sec-Fetch-Site same-origin, or none;
  - carries the header `X-Design-Lab: 1`, which another website cannot send without a CORS preflight, and the server refuses every preflight.
- Every note and every status read must carry the secret. The secret is compared with `hmac.compare_digest`; the tests check that this function is called, not the timing. A note must also carry this server's Origin. The Host header is checked on every request, which stops DNS rebinding.
- It writes only `queue.jsonl` and `<id>.png` in the data folder. Every name is made by the server. The data folder is set to mode 0700. The queue is opened without following symlinks.
- Limits:
  - a body of at most 32 KB;
  - 30 notes, 240 reads and 6 pictures a minute;
  - 64 open connections;
  - 20 seconds to send a request;
  - a queue of at most 8 MB.
- The picture step works like this:
  - It loads only HTML files of the site folder, and refuses other addresses before a browser starts.
  - Inside Chromium every request to another address is aborted, other host names do not resolve, and the proxy is a closed port.
  - Your page's own scripts run there. Chromium's sandbox is on, unless the server was started with `--picture-without-browser-sandbox` (meant only for pages you trust, where the sandbox cannot start; the README says when it is acceptable).
  - A picture step that runs out of time is stopped together with every process it started.
- Note text, and text the panel copies from the page, is cleaned of control and invisible characters (the rule is in `server/lab_text.py`). The panel shows it with textContent only. In the brief it sits inside fences that it cannot close.

## What is in scope

- another website, or a DNS-rebinding page, getting the secret, reading notes or filing a note;
- a request that makes the server write, read or serve a file outside the `--site` and `--data` folders, or a hidden file;
- the picture step loading an address other than the page's own files, or outliving its time limit;
- note text that becomes markup in the panel, or a heading, command or file path in the brief, outside its fence;
- the server listening on an address other than 127.0.0.1 without both flags.

## What is out of scope

- other users and programs on the same computer;
- browser extensions;
- scripts on the pages you serve: they run on the same address as the panel, and they also run in the picture step;
- an agent that follows instructions written inside the brief's fences. The brief marks that text as data, and that is all it can do.
