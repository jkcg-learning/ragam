"""Does a Thompson-sampling bandit over recommendation strategies beat the fixed mix?

Simulation on the challenge dataset (see docs/RECOMMENDATION_EVAL.md, "Bandit" section).
Each held-out playlist plays a listener: they give a theme (the playlist title) and a track
playing (its first track); the rest of the playlist is what they would listen to. Each round,
a policy picks one track; the reward is 1 if that track is in the hidden part (a listen),
0 otherwise (a skip). We count listens over a session of --rounds picks.

Arms (= strategies the product has): title (theme playlists), cooc (goes with the track
playing), popular (generic exploration). Policies compared:
  fixed      the product today: reciprocal-rank fusion of title + cooc, no learning
  uniform    a random arm each round
  thompson   Beta(1, 1) per arm, learns from this listener only
  informed   Thompson with priors estimated on other playlists (calibration half)
  oracle     best single arm for this playlist, chosen in hindsight (upper bound)

Run:  python eval/bandit_sim.py --playlist-files 1 --sample 600
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import Index, load_playlists, m_cooc, m_popular, m_title, rrf, sample_queries  # noqa: E402

ARMS = ('title', 'cooc', 'popular')
DEPTH = 200


def arm_lists(idx, q):
    title, seeds, hidden = q['title'], q['tracks'][:1], set(q['tracks'][1:])
    lists = {'title': m_title(idx, title, seeds, DEPTH), 'cooc': m_cooc(idx, title, seeds, DEPTH),
             'popular': m_popular(idx, title, seeds, DEPTH)}
    return lists, hidden


def play(lists, hidden, rounds, choose, update):
    """One session. choose() -> arm name or None (use the fused list); update(arm, reward)."""
    shown, cursor, listens = set(), {a: 0 for a in lists}, 0
    fused = lists.get('_fused', [])
    for _ in range(rounds):
        arm = choose()
        source = fused if arm is None else lists[arm]
        key = '_fused' if arm is None else arm
        cursor.setdefault(key, 0)
        track = None
        while cursor[key] < len(source):
            t = source[cursor[key]]
            cursor[key] += 1
            if t not in shown:
                track = t
                break
        if track is None:  # this arm is exhausted: counts as a skip, the listener sees nothing new
            reward = 0
        else:
            shown.add(track)
            reward = int(track in hidden)
        listens += reward
        if arm is not None:
            update(arm, reward)
    return listens


def thompson(rng, prior, discount=1.0):
    a = {k: v[0] for k, v in prior.items()}
    b = {k: v[1] for k, v in prior.items()}

    def choose():
        return max(a, key=lambda k: rng.beta(a[k], b[k]))

    def update(arm, reward):
        for k in a:  # forget a little, so the listener's taste can drift
            a[k] = 1 + (a[k] - 1) * discount
            b[k] = 1 + (b[k] - 1) * discount
        a[arm] += reward
        b[arm] += 1 - reward
    return choose, update


def boot(values, rng, n=1000):
    v = np.asarray(values, dtype=float)
    sims = [v[rng.integers(0, len(v), len(v))].mean() for _ in range(n)]
    lo, hi = np.percentile(sims, [2.5, 97.5])
    return round(float(v.mean()), 3), [round(float(lo), 3), round(float(hi), 3)]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--data', default='dataset')
    ap.add_argument('--playlist-files', type=int, default=1)
    ap.add_argument('--sample', type=int, default=600, help='held-out playlists; half calibrate the priors')
    ap.add_argument('--rounds', type=int, default=30, help='picks per session (a demo gives 10 to 30 reactions)')
    ap.add_argument('--repeats', type=int, default=5, help='random sessions per playlist for random policies')
    ap.add_argument('--prior-strength', type=float, default=10, help='pseudo-observations in the informed prior')
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--out', default='eval/results')
    args = ap.parse_args()
    started, rng = time.time(), np.random.default_rng(args.seed)

    print('Loading playlists…', flush=True)
    titles, offsets, items, vocab = load_playlists(args.data, args.playlist_files)
    queries = [q for q in sample_queries(titles, offsets, items, args.sample, args.seed) if len(q['tracks']) > 1]
    print(f'  {len(queries)} held-out playlists', flush=True)
    idx = Index(titles, offsets, items, len(vocab), {q['playlist'] for q in queries})
    sessions = []
    for n, q in enumerate(queries, 1):
        lists, hidden = arm_lists(idx, q)
        lists['_fused'] = rrf([lists['title'], lists['cooc']], DEPTH) if lists['title'] else lists['cooc']
        sessions.append((lists, hidden))
        if n % 100 == 0:
            print(f'  {n}/{len(queries)} candidate lists ({time.time() - started:.0f} s)', flush=True)

    calib, test = sessions[: len(sessions) // 2], sessions[len(sessions) // 2:]
    # Informed prior: per-arm hit rate over the first `rounds` picks of the calibration playlists.
    rate = {}
    for arm in ARMS:
        hits = sum(sum(t in h for t in l[arm][: args.rounds]) for l, h in calib)
        rate[arm] = hits / (args.rounds * len(calib))
    s = args.prior_strength
    informed = {a: (1 + s * rate[a], 1 + s * (1 - rate[a])) for a in ARMS}
    flat = {a: (1.0, 1.0) for a in ARMS}

    def run_policy(make, repeats):
        per = []
        for lists, hidden in test:
            per.append(np.mean([play(lists, hidden, args.rounds, *make()) for _ in range(repeats)]))
        return per

    noop = (lambda arm, r: None)
    policies = {
        'fixed (today: title + cooc fusion)': run_policy(lambda: ((lambda: None), noop), 1),
        'uniform random arm': run_policy(lambda: ((lambda: ARMS[rng.integers(len(ARMS))]), noop), args.repeats),
        'thompson, flat prior': run_policy(lambda: thompson(rng, flat), args.repeats),
        'thompson, informed prior': run_policy(lambda: thompson(rng, informed), args.repeats),
        'thompson, informed + discount 0.9': run_policy(lambda: thompson(rng, informed, 0.9), args.repeats),
    }
    single = {a: run_policy(lambda a=a: ((lambda: a), noop), 1) for a in ARMS}
    for a in ARMS:
        policies[f'single arm: {a}'] = single[a]
    policies['oracle (best arm in hindsight)'] = [max(single[a][i] for a in ARMS) for i in range(len(test))]

    # Atypical listeners: playlists where the theme beats the track playing (title arm > cooc arm).
    theme_led = [i for i in range(len(test)) if single['title'][i] > single['cooc'][i]]
    report = {'config': vars(args), 'seconds': round(time.time() - started), 'test_playlists': len(test),
              'calibration_hit_rate': {a: round(r, 4) for a, r in rate.items()}, 'policies': {}, 'theme_led': {}}
    for name, per in policies.items():
        report['policies'][name] = boot(per, rng)
        if theme_led:
            report['theme_led'][name] = boot([per[i] for i in theme_led], rng)

    # Paired difference against today's fixed mix: same playlists, so the noise between listeners cancels.
    fixed = policies['fixed (today: title + cooc fusion)']
    report['paired_vs_fixed'] = {name: boot([per[i] - fixed[i] for i in range(len(test))], rng)
                                 for name, per in policies.items() if per is not fixed}

    stamp = time.strftime('%Y%m%d-%H%M%S')
    lines = [f'# Bandit simulation {stamp}', '',
             f"Config: `{json.dumps(vars(args))}` · {len(test)} test playlists · {report['seconds']} s", '',
             'Calibration hit rate per arm (first picks): ' + ', '.join(f'{a} {r:.3f}' for a, r in rate.items()), '',
             f'Listens out of {args.rounds} picks (mean, 95 % CI):', '',
             f'| Policy | All listeners | Theme-led listeners (n={len(theme_led)}) |', '| --- | --- | --- |']
    for name in policies:
        m, ci = report['policies'][name]
        t = report['theme_led'].get(name)
        lines.append(f"| {name} | {m} ({ci[0]}–{ci[1]}) | " + (f'{t[0]} ({t[1][0]}–{t[1][1]})' if t else '–') + ' |')
    lines += ['', 'Paired gain over the fixed mix (listens per session, 95 % CI; significant if it excludes 0):', '',
              '| Policy | Gain |', '| --- | --- |']
    for name, (m, ci) in report['paired_vs_fixed'].items():
        lines.append(f'| {name} | {m:+} ({ci[0]:+} to {ci[1]:+}) |')
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f'bandit-{stamp}.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    (out / f'bandit-{stamp}.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines))
    print(f'Saved {out}/bandit-{stamp}.md and .json')


if __name__ == '__main__':
    main()
