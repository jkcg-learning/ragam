"""Thompson sampling over recommendation strategies (arms), learned from the listener's reactions.

Arms: playlist (theme playlists), mix (goes with the track playing: dataset co-occurrence or
Deezer trackMix), artist (artists named in the conversation, verified in the catalogue) and
discovery (cross-genre picks). Each recommended track is credited to one source arm (the one
that contributed most to its score, see recommend.py `reason.arm`), plus discovery if it is one.

Reward: accept / listen -> success, reject / skip -> failure, a neutral play is ignored.

State: {arm: [successes, failures]} in the profile (`bandit`), persisted by learning.py.
Each arm's prior is centred on the pooled acceptance rate of all arms (strength PRIOR_STRENGTH),
so an arm nobody reacted to yet stays at multiplier ~1, and today's hand-tuned weights in
recommend.py carry the offline knowledge (co-occurrence first). /recommendations draws one
theta per arm per request and multiplies that arm's score part by theta / pooled rate.

With no feedback yet, recommend.py does not sample at all: the ranking is exactly the fixed one.
Offline simulation (docs/BANDIT.md): +0.2 listens per 30 picks over the fixed mix (+5 %),
borderline significant; flat priors give nothing, forgetting (discount) makes it worse.
"""
import random

ARMS = ('playlist', 'mix', 'artist', 'discovery')
PRIOR_STRENGTH = 10.0
MIN_MULT, MAX_MULT = 0.25, 4.0


def counts(state, arm):
    pair = (state or {}).get(arm) or [0, 0]
    return float(pair[0]), float(pair[1])


def pooled_rate(state):
    wins = sum(counts(state, a)[0] for a in ARMS)
    losses = sum(counts(state, a)[1] for a in ARMS)
    return (wins + 1) / (wins + losses + 2)


def update(state, arm, success):
    """Record one reaction on an arm. state is mutated and returned."""
    if arm not in ARMS:
        return state
    wins, losses = counts(state, arm)
    state[arm] = [int(wins + bool(success)), int(losses + (not success))]
    return state


def active(state):
    return any(sum(counts(state, a)) for a in ARMS)


def multipliers(state, rng=None):
    """One Thompson draw: {arm: theta / pooled rate}, clamped. All 1.0 while there is no feedback."""
    if not active(state):
        return {a: 1.0 for a in ARMS}
    rng = rng or random
    g = pooled_rate(state)
    out = {}
    for arm in ARMS:
        wins, losses = counts(state, arm)
        theta = rng.betavariate(PRIOR_STRENGTH * g + wins, PRIOR_STRENGTH * (1 - g) + losses)
        out[arm] = round(min(MAX_MULT, max(MIN_MULT, theta / g)), 3)
    return out


def view(state):
    """For the UI: per arm, reactions seen and lift = posterior mean / pooled rate (1 = average)."""
    g = pooled_rate(state)
    out = {}
    for arm in ARMS:
        wins, losses = counts(state, arm)
        mean = (PRIOR_STRENGTH * g + wins) / (PRIOR_STRENGTH + wins + losses)
        out[arm] = {'kept': int(wins), 'dropped': int(losses), 'lift': round(mean / g, 3)}
    return out
