"""ANSWERS L (1 Jan 2027): deliberate breaks of the Instagram mix (saved login + Apify in the same run) and the per-platform Apify budget; each must make tests/test_answers_l_apify.py fail."""
U146D = [
    ('U146D-01', 'contentintel/collectors.py', 'if backend != "extra" and not ig_mix:', 'if backend != "extra":', 'Apify is back to fallback only for Instagram: no alongside read after the saved login returned rows'),
    ('U146D-02', 'contentintel/instagram_mix.py', 'ask = [s for s in seeds(task) if got.get(s.lower(), 0) < max(1, well)]', 'ask = list(seeds(task))', 'Apify is asked again for profiles and hashtags the saved login already returned well (duplicate spend)'),
    ('U146D-03', 'contentintel/instagram_mix.py', '(?:p|reel|reels|tv)/', '(?:p)/', 'only /p/ addresses give a shortcode: a reel and a post of the same code are no longer one'),
    ('U146D-04', 'contentintel/instagram_mix.py', 'if per_creator and who and by_creator.get(who, 0) >= per_creator:', 'if False:', 'the per-creator cap is never applied'),
    ('U146D-05', 'contentintel/apify_platforms.py', '    if est > room:\n', '    if False:\n', 'a read that would pass the platform cap is made anyway'),
    ('U146D-06', 'contentintel/apify_platforms.py', 'in_floor = made < int(cfg.get("floor_calls", 1))', 'in_floor = False', 'the protected floor never lets a platform make its first call'),
    ('U146D-07', 'contentintel/apify_platforms.py', '    if cfg.get("use_reserve"):\n        over', '    if True:\n        over', 'the reserve is used automatically'),
    ('U146D-08', 'contentintel/apify.py', '        if not _pd.ok:\n', '        if False:\n', 'the route ladder makes a read the platform cap refused'),
    ('U146D-09', 'contentintel/apify_platforms.py', 'free = round(pool - plan, 2)', 'free = round(pool, 2)', 'the reconciliation no longer says the $25 plan sits inside the $30 pool'),
    ('U146D-10', 'contentintel/instagram_mix.py', '    if is_named(task):\n        names = [s[1:] for s in labels]', '    if False:\n        names = [s[1:] for s in labels]', 'named creators are asked of the hashtag actor (a refused login no longer hands them to Apify properly)'),
    ('U146D-12', 'contentintel/collectors.py', 'with IGM.reason("OWNER_SPLIT" if _split else None):', 'with IGM.reason("OWNER_SPLIT"):', "a refused saved login is recorded as the owner's alongside rule instead of a route failure"),
    ('U146D-11', 'contentintel/instagram_mix.py', 'merged = [r for r in merged if not shortcode(r) or shortcode(r) not in seen]', 'merged = list(merged)', 'a post found through a creator and a hashtag in the same run is kept twice'),
]
