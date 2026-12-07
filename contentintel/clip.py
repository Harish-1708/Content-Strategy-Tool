"""One place for shortening a sample of text for a log line without cutting a word in half (F18 item 35: 'when the cookies are not expired by d')."""


def clip(text, limit, ellipsis="…"):
    """`text` unchanged when it fits; otherwise cut at the last space before `limit` (a single word longer than the limit is cut as it is) and marked with an ellipsis, so a reader can see it was shortened."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if text[limit] != " " and " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip(" ,;:-") + ellipsis


def last_problem_line(stderr, limit=240):
    """The most useful line of a program's stderr: the last line saying ERROR (or WARN when there is no error), whole and not cut mid-word; otherwise the last line."""
    lines = [ln.strip() for ln in str(stderr or "").splitlines() if ln.strip()]
    if not lines:
        return ""
    for key in (" ERROR", "error", " WARN"):
        hits = [ln for ln in lines if key in ln]
        if hits:
            return clip(hits[-1], limit)
    return clip(lines[-1], limit)
