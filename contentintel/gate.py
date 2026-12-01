"""Completeness gate: decide whether a fetched catalogue can be trusted.

Statuses
  pass         safe to use
  warn         usable, but a person should look (reasons explain why)
  fail         do not use; the previous good snapshot stays in place
  unbaselined  looks fine but no person has confirmed the product count yet
Generation is allowed only for pass and warn.
"""
from dataclasses import dataclass, field

# Common storefront page sizes. A count that equals one of them, without an empty
# final page to prove the end, may simply be the first page.
DEFAULT_PAGE_SIZES = (30, 50, 250)


@dataclass
class GateResult:
    status: str
    count: int
    reasons: list = field(default_factory=list)
    reference_count: int = None
    baseline_count: int = None
    accepted_drop: bool = False             # a fall in the product count that the gate accepted by itself because the store's own data agrees with it (see check_completeness)

    @property
    def can_generate(self):
        return self.status in ("pass", "warn")

    def codes(self, level=None):
        return [r["code"] for r in self.reasons if level is None or r["level"] == level]


def _reason(level, code, message):
    return {"level": level, "code": code, "message": message}


ACCEPTABLE_DROP_CODES = ("drop_vs_last_run", "below_baseline_floor")
STABLE_SYNCS_TO_ACCEPT = 2                  # with no sitemap to agree, the same count seen on this many syncs in a row (6 hours apart) is accepted


def check_completeness(count, meta, *, cfg, reference_count=None, baseline_count=None,
                       feed_handles=None, sitemap_handles=None, problems=None,
                       removed_handles=None, stable_syncs=0):
    meta = meta or {}
    reasons = []

    if count == 0:
        reasons.append(_reason("fail", "empty_catalogue", "The fetch returned no products."))
    if problems:
        sample = ", ".join(p["product_id"] for p in problems[:5])
        reasons.append(_reason("fail", "malformed_products",
                               f"{len(problems)} product(s) could not be read (ids: {sample})."))
    if meta.get("duplicate_ids"):
        reasons.append(_reason("fail", "duplicate_ids",
                               "The same product id came back on more than one page."))
    if meta.get("loop_detected"):
        reasons.append(_reason("fail", "paging_loop",
                               "Paging returned only products already seen, so the end was never confirmed."))
    if meta.get("max_pages_hit"):
        reasons.append(_reason("fail", "no_final_page",
                               "The page limit was reached before an empty page confirmed the end."))

    min_abs = cfg["min_abs_change"]
    if reference_count:
        if count < reference_count:
            drop = (reference_count - count) / reference_count
            gap = reference_count - count
            if drop > cfg["fail_drop"] and gap >= min_abs:
                reasons.append(_reason(
                    "fail", "drop_vs_last_run",
                    f"Product count fell from {reference_count} to {count} ({drop:.0%} drop)."))
            elif drop > cfg["warn_change"] and gap >= min_abs:
                reasons.append(_reason(
                    "warn", "drop_vs_last_run",
                    f"Product count fell from {reference_count} to {count} ({drop:.0%} drop)."))
        elif count > reference_count:
            growth = (count - reference_count) / reference_count
            if growth > cfg["warn_growth"] and count - reference_count >= min_abs:
                reasons.append(_reason(
                    "warn", "growth_vs_last_run",
                    f"Product count grew from {reference_count} to {count} ({growth:.0%})."))

    if baseline_count and count < cfg["baseline_floor"] * baseline_count:
        reasons.append(_reason(
            "fail", "below_baseline_floor",
            f"Product count {count} is below {cfg['baseline_floor']:.0%} of the confirmed "
            f"baseline of {baseline_count}."))

    confirmed_end = meta.get("terminal_empty_page") is True
    if not confirmed_end and count in DEFAULT_PAGE_SIZES:
        reasons.append(_reason(
            "warn", "default_page_size",
            f"The count ({count}) equals a common default page size and no empty final page "
            f"confirms the end. Check this is the whole catalogue."))

    if sitemap_handles is not None:
        if not sitemap_handles:
            reasons.append(_reason("warn", "sitemap_empty",
                                   "The sitemap listed no products, so it could not cross-check the feed."))
        else:
            missing = sorted(set(sitemap_handles) - set(feed_handles or []))
            ratio = len(missing) / len(set(sitemap_handles))
            if missing and ratio > cfg["sitemap_fail_missing"] and len(missing) >= min_abs:
                level = "fail"
            elif missing and ratio > cfg["sitemap_warn_missing"] and len(missing) >= min_abs:
                level = "warn"
            else:
                level = None
            if level:
                reasons.append(_reason(
                    level, "sitemap_mismatch",
                    f"{len(missing)} product(s) in the site sitemap are missing from the feed "
                    f"(for example: {', '.join(missing[:5])})."))

    accepted = False
    drop_reasons = [r for r in reasons if r["code"] in ACCEPTABLE_DROP_CODES and r["level"] == "fail"]
    if drop_reasons:
        # A store's product count goes up and down; it is never the same twice. The count rules exist to catch a PARTIAL fetch, not a real change. So a fall is accepted, automatically and on the record, when the fetch itself is sound
        # (no empty result, no unreadable or repeated product, no paging loop, an empty final page proved the end) AND the store's own data agrees: its sitemap lists the same products as the feed, or, with no sitemap to ask,
        # the same count came back on the last STABLE_SYNCS syncs in a row. Anything else about the fetch still fails as before.
        sound = (count > 0 and not problems and not meta.get("duplicate_ids") and not meta.get("loop_detected") and not meta.get("max_pages_hit") and meta.get("terminal_empty_page") is True
                 and not any(r["level"] == "fail" and r["code"] not in ACCEPTABLE_DROP_CODES for r in reasons))
        sitemap_agrees = sitemap_handles is not None and bool(sitemap_handles) and not any(r["code"] == "sitemap_mismatch" for r in reasons)
        stable = sitemap_handles is None and stable_syncs >= STABLE_SYNCS_TO_ACCEPT
        if sound and (sitemap_agrees or stable):
            evidence = ("the store's own sitemap lists the same products as the feed" if sitemap_agrees else f"the same count came back on the last {stable_syncs} syncs in a row")
            gone = f" Removed since the last good catalogue: {', '.join(sorted(removed_handles)[:12])}{' ...' if len(removed_handles) > 12 else ''}." if removed_handles else ""
            for r in drop_reasons:
                r["level"], r["code"] = "warn", {"drop_vs_last_run": "drop_accepted", "below_baseline_floor": "below_baseline_accepted"}[r["code"]]
                r["message"] += f" Accepted automatically: the fetch reached its end and {evidence}, so this is a real change in the store, not a partial fetch.{gone}"
            accepted = True
    levels = {r["level"] for r in reasons}
    if "fail" in levels:
        status = "fail"
    elif not baseline_count:
        status = "unbaselined"
        reasons.append(_reason("info", "needs_baseline",
                               f"No confirmed baseline yet. A person must confirm the product count "
                               f"({count}) before generation is allowed."))
    elif "warn" in levels:
        status = "warn"
    else:
        status = "pass"
    return GateResult(status=status, count=count, reasons=reasons,
                      reference_count=reference_count, baseline_count=baseline_count, accepted_drop=accepted and status != "fail")
