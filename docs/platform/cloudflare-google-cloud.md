# Phase 2: the Google Cloud + Cloudflare platform (built, tested, NOT switched on)

**Status.** Built in v26 and covered by `tests/test_write_api.py`. Nothing runs live. GitHub Actions + the Google Sheet stays the running platform until the owner says "move".

## The pieces
| Piece | Where | What it does | Cost |
|---|---|---|---|
| Front end | `platform-site/index.html` (static) on **Cloudflare Pages** | One page to write a decision row. Holds no data and no secret: the token is typed into the page and lives only in that browser tab | Free tier |
| Write API | `cloudrun/write-api/server.py` on **Google Cloud Run** | The ONE service that changes anything. Whitelist of actions, tabs and columns; Bearer token compared in constant time; ten wrong tokens lock the caller for five minutes; body capped at 8 KB; a Sheet failure comes back as a 502 that says what failed | Free tier (scales to zero, one instance) |
| Data store | The brands' Google Sheets and Drive | Unchanged. The service uses the service account the Sheets sync already uses | Already in use |

## What stays as it is
Collection, the Idea Bank, briefs and every scheduled run stay in GitHub Actions. Nothing is moved, switched off or redirected by this build.

## The exact steps when the owner decides to switch it on (nothing here is done yet)
1. **Card/account:** Google Cloud needs a billing account attached to the project even for the free tier (a card is requested at sign-up; the free tier does not charge below its limits). **Cloudflare Pages needs no card.** If you want no card at all, the write API can instead run as a Cloudflare Worker: say so and I will build that variant.
2. In Google Cloud: enable Cloud Run and Cloud Build; reuse the existing service account (`GOOGLE_SERVICE_ACCOUNT_JSON`) and give it Editor on the brand Sheets (it already has it for the sync).
3. Add the repository secret `WRITE_API_TOKEN` (24+ random characters). Never in chat.
4. Deploy: `docker build -f cloudrun/write-api/Dockerfile .` through Cloud Build (the same route as `cloudrun/agent-reach/cloudbuild.yaml`), set `WRITE_API_TOKEN`, `GOOGLE_SERVICE_ACCOUNT_JSON` and `ALLOWED_ORIGIN` (the Pages address) on the service.
5. In Cloudflare: Pages > create a project from this repository, build output directory `platform-site`.

## What cannot be known until the live check
That the container builds on Cloud Build, that the service account can append to each brand's Decisions tab (the tab name must exist), and the first real write from the page. This sandbox cannot reach Google Cloud or Cloudflare, so none of those three was run; the handler logic itself (token, lock, whitelist, error paths) is tested.
