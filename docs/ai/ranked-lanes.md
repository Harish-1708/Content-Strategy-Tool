# The pool is never random: one ranked list per job

**The rule (owner's, 2026-11-17).** The free pool (FreeLLMAPI's providers and, when it is wired in, OmniRoute's) is used extensively and the load is spread across it, but never at random. Every piece of work that uses AI providers has its own **ranked list**: the provider best for that exact job first, then backups in order, switching automatically when one fails, with Claude as the final fallback and the overseer, not the workhorse. The lists come from what actually works live in the pool retest, not from guessing. Every future build or feature that uses AI providers gets its own list, built the same way.

## How it works in the tool

- A **lane** in `ai_lanes.yaml` is the ranked list for one kind of work (a `chain` of provider and model, in order). A route is used only if its provider is enabled, approved for the data class, has a credential and is not resting; each provider is paced to its own limits, and when one has no free slot the next is tried first, which is how load is spread. After the lane's own chain comes the shared pool (every approved model), then Claude.
- A **job** is one thing a module asks the pool to do. `contentintel/services.py` (`JOB_LANES`) maps each job to its lane, and `RoutedClaude.for_job(job)` asks that lane. One gateway serves every job. A job with no lane of its own, or an install whose lanes file lacks it, uses `general_json`.
- Jobs and their lanes today:

| Job | Lane | Ranking status |
|---|---|---|
| The foundation chain (one section of positioning and messaging) | `foundation_json` | measured: Pool retest and Provider health (see below) |
| The story-bank refresh: extract facts from a page | `story_extract_json` | measured: Pool retest and Provider health |
| The story-bank refresh: review each fact | `story_review_json` | measured: Pool retest and Provider health |
| Conflict check (refresh and `reclassify-conflicts`, many pairs per call) | `conflict_check_json` | measured: Pool retest and Provider health |
| Every older module (ideas, planning, briefs, deep checks, collectors) | the general lanes and the ten task lanes | designed order, not measured live |

The state now (AUDIT-FIX D05, 2026-12-21): the rankings ARE measured. Actions > Pool retest measures every job's real prompts against the providers (last full measurement 2026-12-19), and the daily Provider health run re-ranks them from live answers (last 2026-12-20); both write the measured order to `data/_shared/ai_rankings.json` (24 jobs), and every run reorders each job's list from it. The seeded order in `ai_lanes.yaml` (Groq, Zhipu, Mistral, OpenRouter, Cloudflare, copied from what the project used before) is only the starting point for a job that has measured nothing yet; a lane description in `ai_lanes.yaml` that still says "RANKING NOT YET MEASURED" describes that seeded chain, not the order the runs actually use.

## How a list is built from live results (the pool retest)

1. For each job, run the real prompts of that job against each candidate provider and model (extraction needs exact quotations and valid JSON; review needs a strict yes/no; conflict check needs the three-way label; the foundation chain needs long careful writing with the required fields).
2. Score each on what the job needs: valid output, the gate and quotation checks passing, speed, and how often the provider is limited or down. Take each provider down in turn and show the next one answers (failover), and show Claude answers when none can.
3. Order the chain best first in `ai_lanes.yaml`, with the evidence (date, runs, results) in the lane's description, and remove the "NOT YET MEASURED" words. A provider that fails the job is left out of that lane's list, not just ranked last.
4. A new build adds its job to `JOB_LANES` and its lane to `ai_lanes.yaml` in the same change; a test fails if the code asks for a job that has no lane, or a lane is unused.

## The pool retest

`python -m contentintel ai rank --jobs all --runs 2 --apply` (Actions > Pool retest) runs each job's real prompts, with inputs whose right answers are known, against every provider and model that can serve it (FreeLLMAPI's and OmniRoute's together). Each answer is scored by a check the code can make (a quotation really in the page, a right verdict, a matching label, a text that avoids a blocked claim). With `--apply` the measured order is written to `data/_shared/ai_rankings.json`; every later run reorders that job's list from it: measured providers best first, a provider that passed nothing left out of that job's list, providers not measured after them in their seeded order. A job that measured nothing keeps its earlier measured order.

## Every workflow uses the pool

Every workflow job that runs `python -m contentintel` sets up the pool with `.github/actions/ai-pool` and carries the provider secrets in its env, except jobs that never call a model (listed with the reason in `tests/test_ranking.py`). A test fails for any new workflow that has neither. A pool that cannot be set up never fails the job; the run prints why Claude answered.

## Not done yet

AUDIT-FIX D05: the providers have been measured per job (Pool retest 2026-12-19; Provider health daily). Only providers that are enabled in `ai_providers.yaml` and have a key are measured. ANSWERS-12 (2026-12-22): the owner added `MISTRAL_API_KEY` and `SILICONFLOW_API_KEY`, so Mistral and SiliconFlow are switched on and their approved models sit in the shared pool: the next Provider health run and Pool retest probe and rank them like every other provider. Cerebras is skipped by the owner (paid): it is reported as "skipped by owner (paid)", never as a missing key.
