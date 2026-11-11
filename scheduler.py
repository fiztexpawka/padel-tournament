"""Padel Americano tournament scheduler.

Format: rotating partners, each match plays until total points = 24.
Hard constraints (per round):
  - No repeat partnerships
  - |sum(team_a) - sum(team_b)| <= max_team_gap
  - |bracket(p1) - bracket(p2)| within EACH team <= max_within_team_spread
  - No back-to-back rests (with documented fallback)
Soft objectives (minimized via scoring):
  - Repeat opponents
  - Team imbalance (gap of 0 preferred over 1)
"""

from __future__ import annotations

import json
import os
import random
from dataclasses import dataclass, field
from itertools import combinations


@dataclass(frozen=True)
class Player:
    name: str
    bracket: int  # 1 (weakest) .. 5 (strongest)


@dataclass(frozen=True)
class Match:
    team_a: tuple[Player, Player]
    team_b: tuple[Player, Player]

    @property
    def players(self) -> tuple[Player, ...]:
        return (*self.team_a, *self.team_b)


@dataclass
class Round:
    matches: list[Match]
    resting: list[Player]


@dataclass
class State:
    partnerships: dict[frozenset, int] = field(default_factory=dict)
    opponents: dict[frozenset, int] = field(default_factory=dict)
    rest_total: dict[str, int] = field(default_factory=dict)
    last_rested: set[str] = field(default_factory=set)

    def commit(self, rnd: Round) -> None:
        for m in rnd.matches:
            self.partnerships[frozenset(m.team_a)] = (
                self.partnerships.get(frozenset(m.team_a), 0) + 1
            )
            self.partnerships[frozenset(m.team_b)] = (
                self.partnerships.get(frozenset(m.team_b), 0) + 1
            )
            for a in m.team_a:
                for b in m.team_b:
                    key = frozenset((a, b))
                    self.opponents[key] = self.opponents.get(key, 0) + 1
        new_last = set()
        for p in rnd.resting:
            self.rest_total[p.name] = self.rest_total.get(p.name, 0) + 1
            new_last.add(p.name)
        self.last_rested = new_last


def pick_resters(
    players: list[Player],
    count: int,
    state: State,
    shuffle_seed: int = 0,
    prefer_keep_brackets: tuple[int, ...] = (),
) -> tuple[list[Player], bool]:
    """Pick `count` players to rest. Returns (resters, fallback_used).

    `prefer_keep_brackets`: brackets we'd rather not rest (e.g. rare ones in mixing rounds).
    Players in those brackets are pushed to the end of the resting queue.
    """
    if count == 0:
        return [], False
    eligible = [p for p in players if p.name not in state.last_rested]
    fallback = False
    if len(eligible) < count:
        eligible = list(players)
        fallback = True
    rng = random.Random(shuffle_seed)
    rng.shuffle(eligible)  # randomize ties so we don't always rest same name-clusters
    eligible.sort(
        key=lambda p: (
            state.rest_total.get(p.name, 0),
            p.name in state.last_rested,
            p.bracket in prefer_keep_brackets,  # False (0) sorts before True (1)
        )
    )
    return eligible[:count], fallback


def _team_min(team: tuple[Player, Player], round_min: int, overrides: dict[str, int]) -> int:
    """Effective minimum within-team spread for this team — round_min plus any per-player override."""
    floor = round_min
    if floor > 0:
        for p in team:
            floor = max(floor, overrides.get(p.name, 0))
    return floor


def build_match(
    group: list[Player],
    state: State,
    max_team_gap: int,
    max_within_team_spread: int,
    min_within_team_spread: int = 0,
    player_min_overrides: dict[str, int] | None = None,
    incompatible_pairs: set[frozenset] | None = None,
) -> Match | None:
    """Pick the most balanced 2v2 satisfying all match-level hard constraints."""
    overrides = player_min_overrides or {}
    incompatible = incompatible_pairs or set()
    a, b, c, d = sorted(group, key=lambda p: p.bracket)
    configs = [
        ((a, d), (b, c)),
        ((a, c), (b, d)),
        ((a, b), (c, d)),
    ]
    best: Match | None = None
    best_gap = float("inf")
    for t1, t2 in configs:
        # Team-only incompatibility: skip configs where an incompatible pair would be teammates.
        if frozenset((t1[0].name, t1[1].name)) in incompatible:
            continue
        if frozenset((t2[0].name, t2[1].name)) in incompatible:
            continue
        s1 = abs(t1[0].bracket - t1[1].bracket)
        s2 = abs(t2[0].bracket - t2[1].bracket)
        if s1 > max_within_team_spread or s2 > max_within_team_spread:
            continue
        if s1 < _team_min(t1, min_within_team_spread, overrides):
            continue
        if s2 < _team_min(t2, min_within_team_spread, overrides):
            continue
        if state.partnerships.get(frozenset(t1), 0) > 0:
            continue
        if state.partnerships.get(frozenset(t2), 0) > 0:
            continue
        # Hard cap: nobody opposes the same player a 3rd time.
        too_many_opp = False
        for x in t1:
            for y in t2:
                if state.opponents.get(frozenset((x, y)), 0) >= 2:
                    too_many_opp = True
                    break
            if too_many_opp:
                break
        if too_many_opp:
            continue
        gap = abs((t1[0].bracket + t1[1].bracket) - (t2[0].bracket + t2[1].bracket))
        if gap > max_team_gap:
            continue
        if gap < best_gap:
            best_gap = gap
            best = Match(team_a=t1, team_b=t2)
    return best


def match_score(match: Match, state: State) -> int:
    score = 0
    for a in match.team_a:
        for b in match.team_b:
            score += state.opponents.get(frozenset((a, b)), 0) * 5
    sum_a = sum(p.bracket for p in match.team_a)
    sum_b = sum(p.bracket for p in match.team_b)
    # Strongly prefer team-sum gap=0; allow gap=1 only when no gap=0 grouping exists.
    score += abs(sum_a - sum_b) * 30
    brackets = [p.bracket for p in match.players]
    score += (max(brackets) - min(brackets))  # mild preference for tighter matches
    return score


def form_matches(
    active: list[Player],
    state: State,
    max_team_gap: int,
    max_within_team_spread: int,
    min_within_team_spread: int = 0,
    player_min_overrides: dict[str, int] | None = None,
    incompatible_pairs: set[frozenset] | None = None,
    shuffle_seed: int = 0,
    max_iters: int = 500_000,
) -> list[Match] | None:
    """Recursive backtracking: anchor on highest-bracket player, try every valid trio.

    `shuffle_seed` shuffles within-bracket positions so tie-breaks vary across rounds
    (the recursive search picks the first-found best-score arrangement, so ordering
    matters when multiple arrangements score equally).
    """
    shuffled = list(active)
    random.Random(shuffle_seed).shuffle(shuffled)
    # Stable sort preserves the shuffled order within each bracket.
    active_sorted = sorted(shuffled, key=lambda p: -p.bracket)
    best: list[list[Match] | None] = [None]
    best_score = [float("inf")]
    iters = [0]

    def recurse(remaining, matches_so_far, score_so_far):
        if iters[0] >= max_iters:
            return
        iters[0] += 1
        if score_so_far >= best_score[0]:
            return
        if not remaining:
            best_score[0] = score_so_far
            best[0] = list(matches_so_far)
            return

        anchor = remaining[0]
        pool = remaining[1:]
        scored_trios = []
        for trio in combinations(pool, 3):
            m = build_match(
                [anchor, *trio],
                state,
                max_team_gap,
                max_within_team_spread,
                min_within_team_spread,
                player_min_overrides,
                incompatible_pairs,
            )
            if m is None:
                continue
            s = match_score(m, state)
            scored_trios.append((s, trio, m))
        scored_trios.sort(key=lambda x: x[0])

        for s, trio, match in scored_trios:
            trio_set = set(trio)
            new_remaining = [p for p in pool if p not in trio_set]
            recurse(new_remaining, matches_so_far + [match], score_so_far + s)

    recurse(active_sorted, [], 0)
    return best[0]


def generate_round(
    players: list[Player],
    courts: int,
    max_team_gap: int,
    max_within_team_spread: int,
    min_within_team_spread: int,
    player_min_overrides: dict[str, int],
    incompatible_pairs: set[frozenset],
    state: State,
    round_num: int,
    rest_attempts: int = 300,
) -> Round | None:
    rest_count = len(players) - 4 * courts
    if rest_count < 0:
        raise ValueError(f"Need {4 * courts} players for {courts} courts, got {len(players)}")

    # In mixing rounds (min spread > 0), keep extreme brackets active so
    # mid-bracket players still have valid partners.
    prefer_keep = (1, 5) if min_within_team_spread > 0 else ()
    # Per-round seed base — varies rest tie-breaks AND form_matches search order
    # so the same player doesn't keep getting the same draws round after round.
    round_seed_base = round_num * 9973
    # Try multiple rest selections — constrained rounds may need a specific
    # rest distribution to leave a feasible playing pool.
    for attempt in range(rest_attempts):
        resters, fallback = pick_resters(
            players, rest_count, state,
            shuffle_seed=round_seed_base + attempt,
            prefer_keep_brackets=prefer_keep,
        )
        rester_names = {p.name for p in resters}
        active = [p for p in players if p.name not in rester_names]
        matches = form_matches(
            active,
            state,
            max_team_gap,
            max_within_team_spread,
            min_within_team_spread,
            player_min_overrides,
            incompatible_pairs,
            shuffle_seed=round_seed_base + attempt,
        )
        if matches is not None:
            if fallback:
                print(f"  [warn] back-to-back rest fallback used in round {round_num}")
            return Round(matches=matches, resting=resters)
    return None


def generate_schedule(
    players: list[Player],
    courts_per_round: list[int],
    max_within_team_spread_per_round: list[int],
    min_within_team_spread_per_round: list[int],
    max_team_gap: int,
    player_min_overrides: dict[str, int],
    incompatible_pairs: set[frozenset] | None = None,
) -> list[Round]:
    incompatible_pairs = incompatible_pairs or set()
    n = len(courts_per_round)
    if not (len(max_within_team_spread_per_round) == n == len(min_within_team_spread_per_round)):
        raise ValueError("All per-round lists must be the same length")
    state = State()
    schedule: list[Round] = []
    for i in range(n):
        rnd = generate_round(
            players,
            courts=courts_per_round[i],
            max_team_gap=max_team_gap,
            max_within_team_spread=max_within_team_spread_per_round[i],
            min_within_team_spread=min_within_team_spread_per_round[i],
            player_min_overrides=player_min_overrides,
            incompatible_pairs=incompatible_pairs,
            state=state,
            round_num=i + 1,
        )
        if rnd is None:
            print(f"\n[debug] Schedule so far ({i} rounds):")
            print_schedule(schedule)
            print(f"\n[debug] State going into failed round {i + 1}:")
            print(f"  last_rested: {sorted(state.last_rested)}")
            forced_active = [p for p in players if p.name in state.last_rested]
            forced_brackets = sorted(p.bracket for p in forced_active)
            print(f"  forced active (must play): {len(forced_active)} players, brackets {forced_brackets}")
            raise RuntimeError(
                f"Could not generate round {i + 1} "
                f"(courts={courts_per_round[i]}, "
                f"max_spread={max_within_team_spread_per_round[i]}, "
                f"min_spread={min_within_team_spread_per_round[i]}). "
                "Try relaxing constraints or check player distribution."
            )
        state.commit(rnd)
        schedule.append(rnd)
    return schedule


def print_schedule(schedule: list[Round]) -> None:
    for i, r in enumerate(schedule, 1):
        print(f"\n=== Round {i} ({len(r.matches)} courts) ===")
        for j, m in enumerate(r.matches, 1):
            a1, a2 = m.team_a
            b1, b2 = m.team_b
            print(
                f"  Court {j}: "
                f"{a1.name}({a1.bracket})+{a2.name}({a2.bracket})  "
                f"vs  "
                f"{b1.name}({b1.bracket})+{b2.name}({b2.bracket})"
            )
        if r.resting:
            print(f"  Resting: {', '.join(p.name for p in r.resting)}")


def audit(schedule: list[Round], players: list[Player]) -> None:
    state = State()
    back_to_back = 0
    prev_resting: set[str] = set()
    play_count = {p.name: 0 for p in players}
    for r in schedule:
        now_resting = {p.name for p in r.resting}
        back_to_back += len(now_resting & prev_resting)
        prev_resting = now_resting
        for m in r.matches:
            for p in m.players:
                play_count[p.name] += 1
        state.commit(r)
    repeat_partners = sum(1 for v in state.partnerships.values() if v > 1)
    repeat_opps = sum(v - 1 for v in state.opponents.values() if v > 1)
    print("\n=== Audit ===")
    print(f"Repeat partnerships: {repeat_partners}")
    print(f"Repeat opponent pairings: {repeat_opps}")
    print(f"Back-to-back rests: {back_to_back}")
    by_count = {}
    for name, c in play_count.items():
        by_count.setdefault(c, []).append(name)
    print("Plays per player:")
    for c in sorted(by_count):
        print(f"  {c} matches: {', '.join(sorted(by_count[c]))}")


def load_players(path: str) -> tuple[list[Player], set[frozenset]]:
    """Load players. CSV columns: name, bracket, [with_alyona].

    `with_alyona` (optional, default 1): 1 = compatible, 0 = cannot share a court with Alyona.
    Returns (players, incompatible_pairs) where incompatible_pairs is a set of
    frozenset({nameA, nameB}) — court-mates that are NOT allowed.
    """
    players: list[Player] = []
    alyona_blocked: set[str] = set()
    with open(path) as f:
        first = True
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if first and line.lower().startswith("name"):
                first = False
                continue
            first = False
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 2:
                raise ValueError(f"Bad line in {path}: {raw!r}")
            name, bracket_str = parts[0], parts[1]
            bracket = int(bracket_str)
            if not 1 <= bracket <= 5:
                raise ValueError(f"Bracket for {name} must be 1..5, got {bracket}")
            if len(parts) >= 3 and parts[2] != "":
                marker = parts[2].strip()
                # Accept "1"/"+"/"yes" as compatible; "0"/"-"/"no" as incompatible.
                incompatible = marker in {"0", "-", "no", "n", "false"}
                if incompatible and name != "Alyona":
                    alyona_blocked.add(name)
            players.append(Player(name=name, bracket=bracket))
    incompatible_pairs = {frozenset(("Alyona", n)) for n in alyona_blocked}
    return players, incompatible_pairs


def _parse_value(v: str):
    v = v.strip()
    if v.startswith("[") and v.endswith("]"):
        inner = v[1:-1].strip()
        if not inner:
            return []
        items = [x.strip() for x in inner.split(",")]
        out = []
        for it in items:
            if (it.startswith('"') and it.endswith('"')) or (it.startswith("'") and it.endswith("'")):
                out.append(it[1:-1])
            else:
                try:
                    out.append(int(it))
                except ValueError:
                    out.append(it)
        return out
    try:
        return int(v)
    except ValueError:
        return v  # plain string


def load_config(path: str) -> dict:
    """Tiny YAML-subset parser: supports `key: value` and one-level nested dicts."""
    cfg: dict = {}
    current_dict: dict | None = None
    with open(path) as f:
        for raw in f:
            no_comment = raw.split("#", 1)[0].rstrip("\n")
            stripped = no_comment.strip()
            if not stripped or ":" not in stripped:
                continue
            indented = no_comment.startswith((" ", "\t"))
            k, v = stripped.split(":", 1)
            k = k.strip()
            v = v.strip()
            if indented:
                if current_dict is None:
                    raise ValueError(f"Indented line without parent dict: {raw!r}")
                current_dict[k] = _parse_value(v)
            elif v == "":
                current_dict = {}
                cfg[k] = current_dict
            else:
                current_dict = None
                cfg[k] = _parse_value(v)
    return cfg


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(os.path.join(here, "config.yaml"))
    players, incompatible_pairs = load_players(os.path.join(here, "players.csv"))

    courts_per_round = cfg["courts_per_round"]
    max_spread_per_round = cfg["max_within_team_spread_per_round"]
    min_spread_per_round = cfg.get("min_within_team_spread_per_round", [0] * len(courts_per_round))
    player_min_overrides = cfg.get("player_min_spread", {}) or {}
    max_team_gap = cfg["max_team_gap"]
    random.seed(cfg.get("seed", 42))

    print(f"Loaded {len(players)} players, {len(courts_per_round)} rounds")
    print(f"Courts per round: {courts_per_round}")
    print(f"Max within-team spread per round: {max_spread_per_round}")
    print(f"Min within-team spread per round: {min_spread_per_round}")
    if player_min_overrides:
        print(f"Per-player min spread overrides: {player_min_overrides}")
    if incompatible_pairs:
        readable = sorted("+".join(sorted(p)) for p in incompatible_pairs)
        print(f"Incompatible team pairs ({len(incompatible_pairs)}): {readable}")
    max_needed = max(c * 4 for c in courts_per_round)
    if len(players) < max_needed:
        raise SystemExit(f"Not enough players: need at least {max_needed} for max courts")

    schedule = generate_schedule(
        players,
        courts_per_round,
        max_spread_per_round,
        min_spread_per_round,
        max_team_gap,
        player_min_overrides,
        incompatible_pairs,
    )
    print_schedule(schedule)
    audit(schedule, players)

    # Write JSON for the HTML renderer.
    json_path = os.path.join(here, "schedule.json")

    def _player(p: Player) -> dict:
        return {"name": p.name, "bracket": p.bracket}

    court_names: list = cfg.get("court_names", []) or []

    state = State()
    play_count: dict[str, int] = {p.name: 0 for p in players}
    back_to_back = 0
    prev_resting: set[str] = set()
    rounds_data: list[dict] = []
    for i, r in enumerate(schedule):
        now_resting = {p.name for p in r.resting}
        back_to_back += len(now_resting & prev_resting)
        prev_resting = now_resting
        for m in r.matches:
            for p in m.players:
                play_count[p.name] += 1
        state.commit(r)
        rounds_data.append({
            "round": i + 1,
            "courts": courts_per_round[i],
            "max_spread": max_spread_per_round[i],
            "min_spread": min_spread_per_round[i],
            "matches": [
                {
                    "court": j + 1,
                    "court_name": court_names[j] if j < len(court_names) else f"Court {j + 1}",
                    "team_a": [_player(p) for p in m.team_a],
                    "team_b": [_player(p) for p in m.team_b],
                    "team_a_sum": sum(p.bracket for p in m.team_a),
                    "team_b_sum": sum(p.bracket for p in m.team_b),
                }
                for j, m in enumerate(r.matches)
            ],
            "resting": [_player(p) for p in r.resting],
        })
    repeat_partners = sum(1 for v in state.partnerships.values() if v > 1)
    repeat_opps = sum(v - 1 for v in state.opponents.values() if v > 1)
    payload = {
        "players": [_player(p) for p in players],
        "config": {
            "courts_per_round": courts_per_round,
            "max_spread_per_round": max_spread_per_round,
            "min_spread_per_round": min_spread_per_round,
            "max_team_gap": max_team_gap,
            "player_min_overrides": player_min_overrides,
        },
        "rounds": rounds_data,
        "audit": {
            "repeat_partners": repeat_partners,
            "repeat_opponents": repeat_opps,
            "back_to_back_rests": back_to_back,
            "play_count": play_count,
        },
    }
    with open(json_path, "w") as f:
        json.dump(payload, f, indent=2)
    print(f"\nWrote {json_path}")

    # Public copy: same data with bracket fields stripped, for GitHub Pages.
    def strip_brackets(obj):
        if isinstance(obj, dict):
            return {k: strip_brackets(v) for k, v in obj.items() if k != "bracket"}
        if isinstance(obj, list):
            return [strip_brackets(x) for x in obj]
        return obj

    docs_dir = os.path.join(here, "docs")
    if os.path.isdir(docs_dir):
        public_path = os.path.join(docs_dir, "schedule.json")
        with open(public_path, "w") as f:
            json.dump(strip_brackets(payload), f, indent=2)
        print(f"Wrote {public_path}")
