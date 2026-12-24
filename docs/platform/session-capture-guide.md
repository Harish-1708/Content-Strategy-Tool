# Stored login sessions: how to set one up (owner guide)

**What this is for.** Instagram, X, TikTok, Reddit, Facebook, LinkedIn, Xiaohongshu and Boss cannot be read from a GitHub-hosted runner the way the other channels can, because they need a logged-in browser. A **stored session** is a copy of the login you made once, kept in a GitHub Secret. The tool uses it as the **second** route: the normal route is tried first, the stored session second, the search layer third, and if none works the channel is **skipped with the true reason**. A missing or expired session never turns a run red.

**What it is not.** It is not a password stored anywhere, and the tool never logs in with a password on a run. It does not make keyword search work on Instagram, TikTok, Xiaohongshu, Facebook or LinkedIn from a GitHub machine (those sites check the browser, the address and the login together). It buys: **real search on X**, and **single posts, profiles or Pages** on the others, at low volume. For keyword search on those, the honest routes are a broker (Apify, your decision) or the search layer.

**Use a dedicated account, not your personal one.** Automated use from a data-centre address can get an account locked, especially on Facebook and Instagram. Since most of these accounts have no two-factor login, a leaked session is a full takeover: the session secret is the only thing standing between a thief and the account. Keep it in GitHub Secrets only, never in chat, email or a file in the repository.

## The easy way (no Python, no Playwright): export the cookies from your browser

This is the same thing you already do for `GEMINI_COOKIES` and the Instagram cookies.

1. In the browser, log in to the platform with the dedicated account.
2. Open your cookie-export extension on that site and export as **JSON**. Copy all of it.
3. In the repository: **Settings > Secrets and variables > Actions > New repository secret.** Name it exactly as in the table below. Paste the JSON as the value. Save.
4. Log out of that account in that browser profile **only if you want the session revoked**. (Logging out ends the session, so do not log out if you want to keep using it.)

## The other way (a saved file, from your own machine)

Only if you want the full browser state (cookies plus saved page data). You need Python on your own machine, once:

```
pip install playwright
playwright install chromium
python -m contentintel.sessions capture --platform x
python -m contentintel.sessions encode --in x_session.json
```

A browser opens; log in yourself; come back and press Enter. The second command writes `x_session.json.b64.txt`; open it, copy all of its text, paste it as the secret, then **delete both files** from your machine. (The files are ignored by git, so they cannot be committed by accident.)

## The secrets

| Platform | Secret name | What the session can do | Roughly how long it lasts |
|---|---|---|---|
| X | `X_SESSION_B64` | search, timelines, users (the best case; the spare account must be phone-verified for search) | months |
| Instagram | `INSTAGRAM_SESSION_B64` | single posts and profiles, low volume; not keyword search | about 90 days |
| TikTok | `TIKTOK_SESSION_B64` | single known videos; not search | about 30 days |
| Reddit | `REDDIT_SESSION_B64` | reads, only while Reddit allows them (its own API closes in March 2027) | weeks to months |
| Facebook | `FACEBOOK_SESSION_B64` | named public Pages; not keyword search | about 90 days |
| LinkedIn | `LINKEDIN_SESSION_B64` | public post reads where possible (high detection risk) | about a year |
| Xiaohongshu | `XIAOHONGSHU_SESSION_B64` | single notes; not search | weeks |
| Boss (Zhipin) | `BOSS_SESSION_B64` | to be decided by a live check | unknown |

The value can be the cookie export pasted as it is, the base64 text from the `encode` command, or a base64 of either. Your existing `INSTAGRAM_COOKIES`, `TIKTOK_COOKIES` and `GEMINI_COOKIES` secrets stay exactly as they are.

## Checking a session without any request

`python -m contentintel.sessions status` (or the Connections Health tab, once wired) shows, for each platform: **unknown** (never set up), **down** (the secret cannot be used: the reason says why), **degraded** (expired, or expiring within 7 days: the reason gives the date) or **healthy**. It reads the cookies' own expiry dates, so it tells you a session has expired **before** any request is made. "Healthy" means *present and not expired*; until a real run has proved the platform accepts it from a runner, it is also marked **not yet proved against the live site**.

## When a session stops working

The tool says which platform, and why: `expired on 2026-12-01`, `missing the cookie sessionid (the capture was not logged in)`, or `the page ended up at a login, checkpoint or challenge address`. Then: log in again with the dedicated account in a browser, export again, and replace the secret. Nothing is retried in a loop and nothing is logged in automatically.

If you ever think a session leaked: on that platform, **log out of all sessions** (and change the password), then capture a new one.

## What is checked on every use

Before a session is used the tool checks, with no request: the secret decodes, it holds the platform's own cookies (not another site's), the cookies that matter are all there and none has expired. When a page is loaded with the session, it must really be the logged-in site: the address is compared in lower case (so `/Login` counts as a login), a redirect to a login, checkpoint or challenge address fails, the logged-out wording fails, and a page with no sign of being logged in fails. **Any doubt means "not logged in".**


## Proving each platform live (Update 50)

Nothing is proved until a real run has shown the platform accepts the session from a GitHub runner. Two places do that, and each platform always gets **its own line**, so you can see which one works and which one does not:

- **Actions > Stored login sessions > Run workflow.** `what = check` (the default) loads each platform's stored session, opens that platform's own page in the Scrapling browser and judges whether it shows a logged-in state; `what = list` shows what is stored with no request at all; `what = read` reads one logged-in page (choose the platform and paste an address on that platform's own site). Pick one platform or all.
- **Actions > Acceptance** runs the same check as a step of its own (`Stored login sessions`), and its summary has a `Stored login sessions` section.

The result for each platform is one of:

| Result | Meaning | Does it turn the run red? |
|---|---|---|
| ACCEPTED | the platform's own page showed a logged-in state | no |
| UNCONFIRMED | the browser could not be used, so the page was read over plain HTTP and this platform may only show its logged-in state in a browser. The line gives the browser library's own reason | no |
| BLOCKED | the platform showed the runner a bot-check or challenge page, even with the stored session, so the session itself could not be judged. The session is asked for **once only**, never again after a challenge. This is the platform blocking the runner, not a bad session | no |
| REJECTED | the platform showed a login or checkpoint page, the wrong site, or answered 401/403: capture a new session (a repeat means the platform blocks runners) | **yes** |
| EXPIRED | a cookie that matters has passed its date: capture a new session | **yes** |
| BAD CAPTURE | the secret is not a usable session (wrong site, not logged in, damaged): capture again | **yes** |
| CANNOT CHECK | the check could not be made here (no worker, no network, a timeout): nothing was learned | no |
| NOT SET UP | the secret is not added yet | no |
| OFF | you switched it off (`services.stored_sessions.channels.<platform>`, or the master switch) | no |

**ACCEPTED means** the platform's own page, loaded with the stored session from the runner, showed a logged-in state. It does **not** mean every kind of read works: the table above lists what each platform is expected to allow, and a keyword search through a session is not expected to work on most of them. The logged-in markers for each platform are best guesses until a live run confirms them, which is why any doubt counts as not logged in.

A passed check is live proof for **14 days**. A later refusal, an expiry, or removing the secret voids it. The fallback chain (`what = read`) tries the plain reader first, then the stored session, then an honest skip, and it only uses a session on that platform's own hosts, only while the owner has it on, and only while a passed check is current. A session is never sent to any other site.

The states and dates are saved to `data/_shared/sessions_health.json` (never a secret value). Dummy accounts only, never a main account.

## What a check prints about each page (Update 52)

Under every platform that was really checked, the log now says what its page showed, with no secret in it:

- **page:** whether it was read with the browser or over plain HTTP, the HTTP status, the address it landed on (never the part after a `?` or `#`) and the page title;
- **cookies sent (names) / the platform sent back (names):** names only, never a value. A session cookie that is missing from the second list, or replaced, is the platform ending the session;
- **logged-in markers found:** which of the markers were and were not in the page, so a wrong marker can be corrected from a real page;
- **logged-out wording:** looked for in the **visible text** only. A logged-in page can hold that wording in its translations, so wording found only in the page's code is listed but not counted;
- **password field on the page**, a **login or challenge word in the address**, and the **first words of the visible text** (at most 240 characters; a dummy account's page, so nothing private is expected);
- **the worker said:** the worker's own error, if it gave one.

An ACCEPTED platform gets one line. The logged-in markers for each platform are still best guesses: this evidence is how they get corrected.

## X, and the last resort

If x.com shows the runner a bot-check (BLOCKED), the check asks X's own profile interface through twscrape, but only for X, only with the two cookies already stored (and `twid` to know which profile), and it reads one profile. Accepted means ACCEPTED *through twscrape*: X accepts the session, but the browser read of x.com is **not** proved, so the read chain does not use it. A rejection (cookies not accepted, account locked) is REJECTED with X's own reason; anything that could not be judged stays BLOCKED. twscrape's usage reporting is switched off. The environment is installed only when an X session is stored.

## Discovery: when neither the page nor the session can be read

`what = read` now tries the plain reader, then the stored session, then **discovery**: one search about the address through the search layer (Serper, then Tavily, then Exa: the first that has a key; Exa's search here returns titles and links only, so it is asked last), which returns titles and snippets about the address rather than the page, with no login. The result says so. It is off when no search key is passed to the run. Research (the collectors) does not use stored sessions at all, so a rejected session changes nothing there.

## What the session adds: `what = compare` (Update 54)

Before a session is wired into the collectors, the question is what it adds over a plain read. `Actions > Stored login sessions > what = compare` (choose the platform and an address on that platform's own site) reads the **same address twice**: once with no login and once through the stored session (only when the owner has it on and a check passed in the last 14 days). It prints both (characters read, where it landed, the title, the first words) and a verdict: "the session adds content: N more characters and M words the public read did not show", or "adds little or nothing here", or "only the session read works", or "neither works". One attempt each; a session is never sent to another site.

Run it on a handful of real addresses (a competitor's TikTok profile, a Facebook page, a LinkedIn company page, a hashtag or search page) before deciding anything: the answer will differ by platform and by kind of page. For example, X's public profile was readable with no login at all.

## What the first compare runs showed (2026-11-13)

Four addresses were read with no login and through the session. **The sessions added nothing on any of them**, so they are not wired into the collectors:

- **TikTok profile:** the public read returned the profile (name, 405 following, 73.3K followers, 1.8M likes, the bio line); the session read hit a puzzle (captcha) page and returned 38 characters.
- **Facebook page:** neither read returned any text (the page draws itself after it loads; reads now wait for it).
- **LinkedIn company page:** the public read returned the page's About text (2,730 characters); the session read was refused by LinkedIn with an error status, which is its own refusal of an automated visit.
- **X profile:** blocked on the public read this time (X is intermittent: an earlier run read the public profile), and the session was not used because it was never proved.

What that suggests: the stored sessions prove a login works, but from GitHub's servers a logged-in visit is **more** likely to be challenged than a public one. The useful finding is the public read: a competitor's public profile page gives follower counts, likes and the bio, which could be snapshotted over time without any session. That is a different (and simpler) collector from the one the sessions were built for, and it is only worth building if you want it.

X is **intermittent** from GitHub's servers. On 13 Nov 2026 x.com showed the browser a bot-check and X's profile interface answered 403 to twscrape (BLOCKED). On 14 Nov 2026 (check #26) the browser reached x.com/home with the stored session and X was **ACCEPTED for the first time** (logged-in markers found: "isloggedin":true, the sidebar column, the compose link). So the verdict for X is whatever the latest check says; a BLOCKED does not mean the session is bad, and an ACCEPTED does not promise the next run.

## Using the proved sessions for research: not wired yet, and why

The collectors read through the existing routes; the stored sessions are not used by them. What a session could add is the **text of a specific page that a visitor without a login does not get**, read through a real browser. It is not a search interface, not an API and not structured data: a read returns what a page shows as text.

If the comparison shows a platform's session adds real content, the wiring would be: for each competitor handle in a brand file, a "social page read" collector reads the profile page through the chain (plain reader, then the stored session if proved, then discovery), stores the text in the corpus with its route, lets the AI judge score it, and shows the route's health in the Collector Health tab (healthy while a check passed in the last 14 days). That is a small, honest gain: the recent posts, captions and visible numbers of a competitor's page. It is not a way to search a platform or pull trending feeds at volume, which is also where accounts get blocked.

For a platform whose session is rejected or blocked, the other paths are the plain public read (often enough: see X above), and discovery (search-engine titles and snippets about the address).

## Reads that return nothing useful

A read that comes back as a script shell (a title, an icon name, an image) is no longer reported as success: image data is replaced by `[image]`, and a page with fewer than 12 real words or 80 characters counts as unreadable, so the chain moves on to the next route (the session, then discovery). A compare says so too. Platforms that draw their page after it loads (Instagram, Facebook, TikTok) are waited for on a read (Instagram also on a check); the page code a check keeps is up to 2,000,000 characters and the log says when it was cut. An error status from the browser (`net::ERR_HTTP_RESPONSE_CODE_FAILURE`, LinkedIn's 999) is shown as a BLOCKED result in plain words, not a failed check.

## Where the results are stored (Update 56)

Two files in `data/_shared/` are committed by the Stored login sessions workflow, so the results outlive the run logs:

- **`sessions_health.json`** (a check): per platform the state, the **whole** reason (it was cut at 300 characters before, which hid twscrape's own "HttpStatusError 403, account timed out for 15 minutes"), when it was checked, the day it was last proved and how, the expiry date and days left, twscrape's answer for X, and the **evidence**: how the page was read, the HTTP status, where it landed, the title, the characters of code and of visible text, which logged-in markers were found and missing, the logged-out wording, whether there was a password field, the script count and element ids, the cookie names sent and sent back, and the worker's error. The page's words are not stored.
- **`sessions_reads.json`** (a read or a compare): the latest 200, newest last. For a read: the address (without any query), the route that answered or none, why nothing did, the quality of what came back, the characters, the title, where it landed, the first 200 characters of what a read with no login (or discovery) returned, and the routes tried. For a compare: the verdict and, for each of the two reads, whether it worked, the characters, the quality, the title, where it landed and why not. **The words of a read through a stored session are never stored**, because the repository may be public.

## Judging what a read returned (Update 56)

A read is judged on its content, not its size. The quality is one of: **real text** (enough characters and enough real words), **script shell** (a title, an icon name and image data: twenty thousand characters of it is still a shell), **challenge page** (a short bot-check or puzzle page: "Drag the puzzle piece", "Performing security verification"), **too little**, or **empty**. Only real text counts as a read; anything else moves the chain on to the next route. A `what = read` that pulled nothing real prints "nothing real was read" with the routes tried and the run is **red**, so a green run means something real was read (or discovery returned snippets, which is labelled "snippets about the address, not the page").

## Where stored sessions stand: the closing position (Update 56)

Four days of live testing settled what the stored sessions are, and what they are not.

**What they are for:** a health check. A session proves, per platform, that the login you captured still works from GitHub's servers, and tells you when it needs a new capture. Proved on 2026-11-13: **Instagram, Reddit and Facebook** (ACCEPTED). They are not used to collect research, because the compare runs showed a logged-in read adds nothing over the public read, and is more likely to be challenged.

**What cannot be fixed from GitHub's servers:** **LinkedIn** (it answers a logged-in automated visit with an error status, 999) always shows as BLOCKED; **X** blocked on 13 Nov 2026 (a bot-check, and 403 from its profile interface) but was ACCEPTED on 14 Nov 2026, so it is intermittent. BLOCKED is not red and leaves any earlier proof alone. Only a different network address would change a block, which is outside what this tool does. **Xiaohongshu** and **Boss** are not set up.

**TikTok** is the flaky one: the same session was accepted and, minutes later, the page showed "We're having trouble playing this video". A page that gives no sign of being logged in **or** logged out is now UNCONFIRMED, not a refusal: the proof is kept, the run is not red, and it is looked at again on the next check. Three such checks in a row (`UNCONFIRMED_LIMIT`) count as a refusal. Real signs of being logged out (the logged-out wording in the visible text, a login address, a 401 or 403) are still a refusal at once.

**Where the research comes from instead:** public pages and search snippets, with no login at all (next section).

## Public profile snapshots (Update 56)

The monitor reads each competitor's **public** social profile once per run and keeps a dated snapshot when it changed: followers, following, likes, posts, employees, the bio, and when it was read. A followers, likes or employees count that moves by at least `social.min_change_pct` (default 5%, and by more than rounding), and a changed bio, become events. The **Social Profiles** tab in each brand's sheet shows the latest numbers with the change since the reading before.

- **TikTok and LinkedIn** are read as public pages in the browser (proved on a real profile: TikTok followers, following, likes and bio; LinkedIn About text and employees). If the browser read fails and a search key is set, the search snippet is used instead.
- **Instagram, Facebook and X** are asked of the search layer, because a runner cannot read their pages: one search per profile, and only the result whose address is **exactly** that account (a near match such as `@brand_` for `@brand` is a different account and is never used). The snippet gives followers, following and posts. Instagram is on by default; Facebook and X are off until you switch them on (`social.facebook`, `social.x`), because their snippets have not been proved.
- **Limits and switches (observatory settings, section `social`):** `max_per_competitor` (default 4), one true/false per platform, `min_change_pct` (5), `max_discovery_per_run` (12 searches per run). A competitor can be excluded with `monitor: {social: false}`.
- **Where the handles come from:** the competitor file (Instagram, TikTok), and the accounts a competitor's own pages link to (now also LinkedIn, Facebook and X).
- A platform refusing the runner is reported in Collector Health (source `competitor_pages`, route `social_profile`) and never stops the monitoring of the competitor's own site. The weekly acceptance run proves the route by reading TikTok's own public profile.
- **Not proved:** counts from a search snippet are rounded (`51K`); Facebook and X snippets; and whether a platform will keep serving its public page to the runner.

## What a rejected check can mean

An expiry date is the earliest of the cookies that are all needed and the **latest** of the either-or ones (Reddit's `reddit_session` or `token_v2`): a short token the platform renews from a long cookie does not set it. Reddit's page shows its logged-in menu as visible text ("Open inbox", "Expand user menu", "Open profile menu"), so those words count as evidence. Instagram's page is a script shell until it has finished loading, so its check waits for the network to go quiet; if a page has no visible text, the evidence prints its shape (script tags, element ids, the no-script note). twscrape's own warnings (why it put the account aside) are now part of its answer.

## The Gmail code reader

Removed in Update 111 (Follow-up 59). It was built and unused: no platform's re-login is automatic (a refused or expired session always ends in "capture a new session by hand"), so nothing could ever have asked it for a code. If a platform's emailed-code login is ever proved live, a reader is added then, with its caller.


## Update 58: what the live runs of Update 56 showed, and what was changed

- **X was ACCEPTED on 14 Nov 2026** (see above). The closing position in Update 56 ("X blocked") is replaced by "X is intermittent".
- **A monitoring run now installs the browser** (the weekly schedule too). Before, only a run with the "scrapling" and "browsers" boxes ticked had it, so a default monitoring run read TikTok and LinkedIn public profiles through "no browser" and fell back to search snippets (monitoring #32: three profiles gave no counts). The log line names what was used: "social profiles: read through the browser and the search layer".
- **A search result about a different account is never used for an address.** Read #24 and #27 of instagram.com/swoveralls returned the top hit @swoveralls_ (51K followers), a different account. Search results that are a profile of another account on the same site are now left out, and the read says so ("Left out: 1 result(s) about a different account (@swoveralls_)"); if the only profile found is another account, nothing is returned and it says so.
- **A snippet with no counts is "not found", not an upstream failure**: the account was found but its text shows no follower, like or post count, so nothing is recorded and nothing is estimated. It no longer counts against the route's health.
- **The refusal wording names LinkedIn only for LinkedIn.** The plain-words line said "LinkedIn does this with status 999" for an Instagram read. Other platforms now get "(the browser does not say which status)". The worker's own error (without the browser's call log) is shown once, not twice.
- **The save step no longer names a file that does not exist yet.** A check writes the verdicts only, so `sessions_reads.json` is not there yet; the step now adds only files that exist and says so for the other.

## Update 60: the session-wiring question, decided

**The evidence read the other way.** In stored sessions #32 the TikTok profile (`freethesheepco`) was read with real counts (122.3K followers, 69 following, 1.6M likes), and the route shown was **primary**: that is the read with **no login**. The session was not used. In monitoring #33 the same public page came back with 60 characters (a half-drawn page); a few minutes later the same read returned in full. So the page is intermittent, and what fixes it is a second try, not a login. Earlier comparisons (Update 54) also showed the session making TikTok worse (a puzzle page the public read did not get).

**Decision: the stored sessions are not wired into the snapshot collector.** Public reads stay public. Instead: a half-drawn page (too little text, a script shell, nothing) is read once more after waiting twice as long (a bot-check is never asked for again). For Instagram, where the browser is refused with or without a login (sessions #30 and #31), counts come from search results, and the reader now takes them from **any** result that is exactly the same account (its profile, its reels page, its posts), never from another account: the Madepants count was in its reels-page result (183 posts, 122K followers); The Oodie has no count in any result, so nothing is recorded.

**What is still true.** Snippets about another account are never used, but a kept snippet may mention another account's name (a reel that says "from @swoveralls_"); that is a caption, not that account's profile, and it is left as written.

## Update 61: TikTok counts, the brand's own handle, and a fresh collect

**TikTok: text without counts.** In monitoring #35 the TikTok pages read as real text (not the 60-character shell) but no counts came out. The page text itself is not in the run summary, so this update (a) reads a page that drew its text but not its counts **once more** after waiting twice as long (a bot-check is never asked again); (b) reads a page that writes the **label first** (`Followers 122.3K`) as well as the layout that worked live (`122.3KFollowers`), choosing the layout that explains more of the page and keeping the proven one on a tie; (c) for TikTok, Instagram, Facebook and X, no longer records a snapshot **without counts** (the counts are the snapshot; it left rows with empty cells) and says instead, in the warning, what the page started with ("the page starts: '...'"). The next monitoring run therefore either shows the counts or shows the first 160 characters of what TikTok served, which tells us whether the counts are absent from the page or in a layout the parser does not know. LinkedIn's About text without counts is still kept.

**The brand's own Instagram is `@swoveralls_`** (confirmed live, 51K followers). Nothing in the repository is configured with the other spelling: the address `instagram.com/swoveralls` was typed into the read workflow. Use `instagram.com/swoveralls_` there. A read of the wrong spelling leaves the real account out ("Left out: ... @swoveralls_"), which is the exact-account rule working as designed, and a read of the right one leaves nothing out.

**Fresh collect.** Collect has a **fresh** option (Actions > Collect > Run workflow, mode collect, tick `fresh`; or `collect --fresh`). It ignores what was collected in the last 3 days and asks every source again now. The item caps still apply (per run and per month, and Apify's), and a source that refuses falls back exactly as before (TikTok hashtag pages fall back to its search address). The report then shows the `N item(s) collected in this run: M new to the Collected tab, K already there` line, which a reused run cannot.

## Update 62: an account that needs you, human-like reads, the main page of a brand

**An account problem is a warning, not a red run.** When Instagram or TikTok shows an account warning (for example an address containing /accounts/suspended) or the login does not work, that source is skipped for the run, the report ends with a NEEDS YOU block and the run prints a `::warning::`; the Meta Ads, the other social sources and the Idea Bank are not lost and the run stays green. A real fault (the browser would not start, the Apify token was rejected, a task that failed for another reason) is still red. The account still rests (collectors.safety.cooldown_days) when the owner turned that guard on. If the dummy account is suspended it needs a new one; if it is alive, its cookies are exported again.

**Human-like reads.** A session logged in with an account browses like a person (contentintel/human.py, the `human:` block of browser.yaml): pauses that vary the way reading time varies, a moment to settle on a page, a moving mouse, a scroll made of several small wheel turns (now and then a little back up), an occasional longer pause as if the person looked away, and a longer break after every 6 to 10 pages. It only looks: it never clicks, likes, follows, posts or messages. A page opened without an account (the public Meta Ads library) keeps its plain pauses. `human: enabled: false` brings back the earlier pauses and jumps. Nothing here is live-tested.

**TikTok's verification page.** TikTok's profile page answered "Verification An unexpected error occurred. Please try again." (monitoring #36). That is a challenge page, so it is now treated as one (it falls back to the search layer, as the_oodie's TikTok did) instead of as page text without counts.

**The main page of a benchmark brand.** Standing rule: the main official page, never a regional one. When the Ad Library cannot settle a brand (nothing found, or two pages with the same name and neither clearly the main one), the collect run searches for its Facebook page with Serper, a reviewer through our AI tools (the gateway first, Claude otherwise) confirms the main official page, and the page id is read from the page itself. If the reviewer picks a regional page while a page that is not regional was found, a person decides. Nothing is ever hardcoded. Pages already marked NEEDS YOU or unresolved are looked at again on the next run (at most the per-run discovery limit, `collectors.benchmarks.discovery_per_run`).

## Update 63: why the benchmark page finder did nothing, and how to run it by itself

In collect #56 the finder (Update 62) resolved neither Chobani nor Dude Wipes because it never ran: the collect workflow did not pass `SERPER_API_KEY`, so the run had no search provider, and nothing in the log said so. Now the workflow passes the key, the collect log lists it among the secrets it can see, and every real collect (and the new mode) prints one line before it starts: **Benchmark page finder: ON** or **Benchmark page finder: OFF: <the reason>** (no Serper search, or no AI client).

**Run only the finder: Actions > Collect > Run workflow > mode `benchmarks`.** It takes about a minute, collects nothing, looks (with Serper, then a reviewer, then a page read for the id) for the main official Facebook page of every benchmark brand the Ad Library could not settle and that you have not decided (at most 10 a run), files what it finds and prints the benchmark list. A page it cannot settle stays NEEDS YOU with the reason (what the search found, what the reviewer said, which page addresses were tried for the id and what each did). Chobani is a DeFi Snacks benchmark and Dude Wipes a DudeRobe benchmark: check those two brands' lists.

**The page id.** An address that already holds the id (facebook.com/people/Name/123..., profile.php?id=123...) needs no page read; otherwise the page, its mobile address and its basic address are tried in turn. Facebook may refuse a GitHub runner; the reason is then in the line, never a guess.

## Update 74: a fresh capture that works the first time (Instagram), and the YouTube cookie (F22)

**Instagram: what the capture must contain.** The Sessions check (Sessions #45) said REJECTED on three checks: Instagram showed its login wall to the stored cookies. A new capture has to hold, for `instagram.com`: a non-empty `sessionid` (the run refuses a capture without it and says so), and, when your browser has them, `csrftoken`, `ds_user_id`, `mid`, `ig_did` and `datr`. Export ALL the cookies of the site, not a selection, and use an extension that exports the HttpOnly ones (`sessionid` is HttpOnly; Cookie-Editor's JSON export includes it). The expiry date shown by Sessions (2027-12-03) is only the cookie's own expiry date. It says nothing about whether Instagram still accepts the session.

**How to export it so it lasts (steps for the GitHub web UI only):**
1. Use the DUMMY Instagram account, never a personal one. In a normal browser on a normal connection, log in once and open one profile page so the session is established.
2. On the `instagram.com` tab, export the cookies as JSON with the extension.
3. Do NOT press "Log out" afterwards, in any browser, and do not log the dummy account in on another browser or phone while the tool uses the capture: a log-out or a new login ends the old session on Instagram's side, which is the most common reason a fresh capture is REJECTED a day later. Close the tab instead.
4. In the repository: Settings > Secrets and variables > Actions > update `INSTAGRAM_SESSION_B64` (or `INSTAGRAM_LOGIN_SESSION`, which is tried first) with the whole export as it is (the raw JSON or its base64 are both accepted).
5. Actions > Sessions > Run workflow, and read the Instagram line. ACCEPTED means done. If it says REJECTED again with a capture made this way, the cause is Instagram refusing the GitHub runner's address, not the capture; that is when the password-backup route (built, off until you say go) is the next step. The tool does not work round a login wall.

**YouTube: the cookie the Retention tool needs.** YouTube answers a hosted runner with "Sign in to confirm you're not a bot" (Retention #75). The tool does not work round that; with a session it reads as a signed-in visitor. What to export: the cookies of `youtube.com` from a DUMMY Google account, as a Netscape `cookies.txt` (the file yt-dlp reads) or as the same kind of JSON list as the Instagram export. yt-dlp's own advice for a session that lasts: open a private (incognito) window, log in, open `https://www.youtube.com/robots.txt` in that same tab, export the `youtube.com` cookies, then close the window without logging out (YouTube rotates a session that stays open in a browser). It should contain `SID`, `__Secure-3PSID`, `SAPISID` or `LOGIN_INFO`; the tool prints a WARNING line if none of these is in the secret. Store it as the GitHub secret `YOUTUBE_COOKIES` (the Footage workflow already reads the same secret). The Retention tool writes the cookies to a temporary file readable only by the run, never prints a value, and deletes the file when the read ends.

## Update 75 (Follow-up 23): the Sessions check tries the Instagram login session first

The Sessions check (Actions > Sessions) now reads Instagram the way the collectors do: it tries `INSTAGRAM_LOGIN_SESSION` first and the older `INSTAGRAM_SESSION_B64` second, and the line it prints names which secret it used (a name, never a value). If the login session is set but unusable, a usable older capture is still tested, so one broken secret never hides a working one; if neither works, the reason names the login session. A fresh capture belongs in `INSTAGRAM_LOGIN_SESSION` (the same capture the collectors use); no Collect run is needed to prove it.


## Answers F update (24 Dec 2026): the Sessions check tries the second Instagram secret, and leaves a debug file

What the runs showed: Stored login sessions #53 to #57 all read `INSTAGRAM_LOGIN_SESSION`, which still held the capture of 22 Dec, and Instagram refused it. The capture of 23 Dec was in `INSTAGRAM_SESSION_B64` (Acceptance #64 read it and Instagram accepted it), but the check never looked at it.

What changes:

- **The second secret is checked when the first is refused.** The check still reads `INSTAGRAM_LOGIN_SESSION` first. When Instagram's own page refuses it (the login wall), the check now loads `INSTAGRAM_SESSION_B64` and checks that too. If that one is accepted, the verdict is ACCEPTED and says which secret was refused and which was accepted, so you know which secret to update or remove. If both are refused, the verdict stays REJECTED and names both.
- **A debug file for every check.** Each Sessions run with `what = check` now has a `debug` artifact. `debug/sessions-check/instagram.json` lists, for each secret checked: the secret's name (never its value), the verdict, the capture's expiry date, the cookie NAMES it holds, where the page landed (no query), the page title, which of browser.yaml's signs (logged in, login wall, signed out, challenge, warning) were on the page, and the name of the picture. The picture is taken with the account's name and picture blurred, and the workflow's scrub step runs over everything before upload. No cookie value, session value or password is ever written.
- The same lines are printed in the log under the verdict (`instagram debug 1: ...`), so the log alone already says what the page showed.

The collectors (Collect and the rest) are unchanged: they already went on from `INSTAGRAM_LOGIN_SESSION` to the saved profile click, then `INSTAGRAM_SESSION_B64`, then `INSTAGRAM_COOKIES`.
