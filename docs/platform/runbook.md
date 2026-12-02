# Runbook: what to do when a run goes wrong

For someone working only through the GitHub website: every step below is a click in **Actions** or an edit in the repository. Nothing here needs a terminal. Each run writes its own plain-language summary on the run page (open the run, then **Summary**); read that first, because it names what failed and why.

## Read a run in 30 seconds
1. Actions > the workflow > the newest run. Green means the job finished, not that every source answered: the summary says which sources produced items.
2. Open **Summary**. A line starting `note:` or naming a secret says what to change. A step marked "continue on error" can fail while the run stays green: its heading in the summary shows the result.
3. Download the **debug** artifact (kept 14 days) only when the summary is not enough: it holds screenshots and page samples.

## Symptom, then what to do
| Symptom | What it usually means | What to do |
|---|---|---|
| Collect shows `login wall` for Instagram or TikTok | The stored session expired or was refused | Run **Sessions** (it tests each secret and prints days left). Replace the failing secret with a fresh capture (see docs/platform/session-capture-guide.md). The Collect summary prints the login chain: which link was tried and what it showed. |
| Collect says an account is **resting** | The site showed a warning; the tool stopped using that account on purpose | Wait for the rest days printed in the summary. Do not rerun with ignore_cooldown unless you accept the risk to the account. |
| Facebook posts: `Facebook did not accept the stored session` | FACEBOOK_SESSION_B64 expired | Refresh it with the Sessions workflow; Apify (if APIFY_TOKEN is set) reads the Pages in the meantime. |
| Apify says out of credit or a key is below the minimum | The monthly budget is spent | The run prints each key's balance first. Wait for the reset or add a key; the browser readers continue without Apify. |
| Reviews report `none held a review list` and name hosts | The shop's review app is not one the tool has a reader for | Send the host names printed in the line; a reader is added for that app. The Judge.me export import is the fallback. |
| Idea Bank run says items are waiting to be scored | No AI route answered | Open **Provider health**; the pool routes and their rests are listed. Items wait and are scored on the next run; nothing is lost. |
| A brief fails with `no usable concepts` | The model answered with the wrong shape | The tool re-asks once by itself. If it still fails, rerun the brief; the failure line shows the answer's shape. |
| Footage fetches no clips | yt-dlp was refused (cookies) or the platform changed | The summary prints which cookie secret yt-dlp was handed. Refresh INSTAGRAM_LOGIN_SESSION first. YouTube stays bot-checked while YOUTUBE_COOKIES is unset (a standing decision). |
| Tests workflow red | A change broke a check | Open the failing test's name in the log; it names the file and the line. Revert the last commit's file if unsure. |

## Routine checks
* **Weekly**: Collect, then look at its Summary and the Idea Bank sheet.
* **After a change**: the Tests workflow must be green before anything else is run.
* **Secrets**: the Sessions workflow reports days left for every stored session. Refresh one when it shows under 14 days.
* **Provider health** runs daily and rewrites the lists of working free providers (five files, committed by the workflow itself). If it shows a provider failing for days it is removed by the workflow and the removal is recorded.

## What the tool never does
It does not post, like, follow, message or publish. It does not use a residential proxy. It never prints a secret's value, only its name.
