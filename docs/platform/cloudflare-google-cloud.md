# Phase 2: the Cloudflare + Google platform (built, tested, NOT switched on) — now with a NO-CARD route

**Status.** Built in v26, corrected in v27 (F28 R9) and covered by `tests/test_write_api.py` and `tests/test_cloudflare_worker.py`. Nothing runs live. GitHub Actions + the Google Sheet stays the running platform until the owner says "move".

## The pieces
| Piece | Where | What it does | Cost |
|---|---|---|---|
| Front end | `platform-site/index.html` (static) on **Cloudflare Pages** | One page to write a decision row. Holds no data and no secret: the token is typed into the page and lives only in that browser tab | Free tier |
| Write API | `cloudrun/write-api/server.py` on **Google Cloud Run** | The ONE service that changes anything. Whitelist of actions, tabs and columns; Bearer token compared in constant time; ten wrong tokens lock the caller for five minutes; body capped at 8 KB; a Sheet failure comes back as a 502 that says what failed | Free tier (scales to zero, one instance) |
| Data store | The brands' Google Sheets and Drive | Unchanged. The service uses the service account the Sheets sync already uses | Already in use |

## What stays as it is
Collection, the Idea Bank, briefs and every scheduled run stay in GitHub Actions. Nothing is moved, switched off or redirected by this build.

## v27 corrections (F28 R9)
- The v26 writer treated `sheets.connect()`'s `(client, email)` tuple as the client, so the first real write would have failed; its tests faked the writer and could not see it. The tests now run the REAL `connect` (only the network call under it is faked), which also exposed a second bug (the sheet map was loaded for one brand only). Both fixed.
- Decisions and Controls tabs: created with their header row when missing; a tab that exists with another header is refused.
- Formula injection: the write is RAW (never parsed) and a value that starts `=`, `+`, `-` or `@` also gets a leading apostrophe.
- Lock-out is PER CALLER address: ten wrong tokens lock that address; the owner elsewhere is not locked out.
- Front end: a read view (latest Decisions or Controls, cells shown as text, never markup) and a Controls form beside the decision form.

## Two ways to run the write API (same endpoints, same rules)
| | Cloudflare Worker (`cloudflare-worker/`) | Google Cloud Run (`cloudrun/write-api/`) |
|---|---|---|
| Card | **None** (Workers free plan) | Google Cloud wants a billing account (card), even for the free tier |
| Tested | Under node, with a real generated key signing the Google token request | In Python with the real `sheets.connect` |
| Lock-out | Per caller; shared across instances only if a free KV namespace `LOCKS` is bound (otherwise per instance, and `/healthz` says so) | Per caller, per instance |
Recommendation: the Worker, because it keeps the no-card rule.

## Steps when the owner says "move" (nothing here is done yet)
1. **Worker route (no card):** Cloudflare dashboard > Workers & Pages > create a Worker from this repository (root `cloudflare-worker`); add the secrets `WRITE_API_TOKEN` (24+ random characters) and `GOOGLE_SERVICE_ACCOUNT_JSON` (the key the Sheets sync already uses); set `SHEETS_JSON` to the ids in `sheets.yaml`; optional free KV namespace bound as `LOCKS`.
2. Cloudflare Pages > create a project from this repository, build output directory `platform-site`.
3. Set the Worker's `ALLOWED_ORIGIN` to the Pages address.
4. Check: open `/healthz`, then write one decision from the page and read it back.
Only the Cloud Run route needs a card; `docs` for that route are below.

## Cloud Run route (needs a Google Cloud billing account)
1. **Card/account:** Google Cloud needs a billing account attached to the project even for the free tier (a card is requested at sign-up; the free tier does not charge below its limits). **Cloudflare Pages needs no card.** If you want no card at all, the write API can instead run as a Cloudflare Worker: say so and I will build that variant.
2. In Google Cloud: enable Cloud Run and Cloud Build; reuse the existing service account (`GOOGLE_SERVICE_ACCOUNT_JSON`) and give it Editor on the brand Sheets (it already has it for the sync).
3. Add the repository secret `WRITE_API_TOKEN` (24+ random characters). Never in chat.
4. Deploy: `docker build -f cloudrun/write-api/Dockerfile .` through Cloud Build (the same route as `cloudrun/agent-reach/cloudbuild.yaml`), set `WRITE_API_TOKEN`, `GOOGLE_SERVICE_ACCOUNT_JSON` and `ALLOWED_ORIGIN` (the Pages address) on the service.
5. In Cloudflare: Pages > create a project from this repository, build output directory `platform-site`.

## What cannot be known until the live check
That the container builds on Cloud Build, that the service account can append to each brand's Decisions tab (the tab name must exist), and the first real write from the page. This sandbox cannot reach Google Cloud or Cloudflare, so none of those three was run; the handler logic itself (token, lock, whitelist, error paths) is tested.
