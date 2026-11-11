"""Predict Americano standings: each match = 24 points split between teams.

For each match:
  - Compute team strength via weakest-link Elo
  - win_prob → share of the 24 points: team_score = 24 * win_prob
  - Both players on a team get the team's predicted score added to their tally

Final: players sorted by total expected points = predicted leaderboard.

Model parameters (tweak at the top of the file):
  ALPHA  – weakest-link weight in team strength (0 = only weak player; 0.5 = mean)
  SCALE  – Elo scale (smaller = more decisive results; larger = more random)

Run: python3 difficulty.py
"""

from __future__ import annotations

import json
import os
from collections import defaultdict


ALPHA = 0.3
SCALE = 400
POINTS_PER_MATCH = 24


def player_elo(bracket: int) -> float:
    return 1000 + bracket * 200


def team_elo(b1: int, b2: int) -> float:
    e1, e2 = player_elo(b1), player_elo(b2)
    lo, hi = min(e1, e2), max(e1, e2)
    return lo + ALPHA * (hi - lo)


def win_prob(my_team: float, opp_team: float) -> float:
    return 1 / (1 + 10 ** ((opp_team - my_team) / SCALE))


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "schedule.json")) as f:
        data = json.load(f)

    stats: dict[str, dict] = defaultdict(
        lambda: {"bracket": 0, "matches": 0, "points": 0.0, "best": 0.0, "worst": 99.0}
    )
    matches_log = []

    for r in data["rounds"]:
        for m in r["matches"]:
            ta_b = [p["bracket"] for p in m["team_a"]]
            tb_b = [p["bracket"] for p in m["team_b"]]
            ta_str = team_elo(*ta_b)
            tb_str = team_elo(*tb_b)
            wp_a = win_prob(ta_str, tb_str)
            score_a = POINTS_PER_MATCH * wp_a
            score_b = POINTS_PER_MATCH - score_a
            matches_log.append({
                "round": r["round"],
                "court": m["court_name"],
                "team_a": m["team_a"],
                "team_b": m["team_b"],
                "score_a": score_a,
                "score_b": score_b,
            })
            for p in m["team_a"]:
                s = stats[p["name"]]
                s["bracket"] = p["bracket"]
                s["matches"] += 1
                s["points"] += score_a
                s["best"] = max(s["best"], score_a)
                s["worst"] = min(s["worst"], score_a)
            for p in m["team_b"]:
                s = stats[p["name"]]
                s["bracket"] = p["bracket"]
                s["matches"] += 1
                s["points"] += score_b
                s["best"] = max(s["best"], score_b)
                s["worst"] = min(s["worst"], score_b)

    rows = sorted(stats.items(), key=lambda x: -x[1]["points"])

    print(f"{'#':>3} {'Player':<12} {'Br':>2} {'M':>2} {'TotalPts':>9} {'Avg/Match':>11} {'Best':>6} {'Worst':>7}")
    print("-" * 60)
    for i, (name, s) in enumerate(rows, 1):
        avg = s["points"] / s["matches"]
        print(
            f"{i:>3} "
            f"{name:<12} "
            f"{s['bracket']:>2} "
            f"{s['matches']:>2} "
            f"{s['points']:>9.1f} "
            f"{avg:>11.2f} "
            f"{s['best']:>6.1f} "
            f"{s['worst']:>7.1f}"
        )

    print()
    total = sum(s["points"] for _, s in rows)
    expected_total = len(matches_log) * POINTS_PER_MATCH * 2  # 2 players per team × 2 teams
    print(f"Total points distributed: {total:.1f} (expected: {expected_total})")
    print(f"Matches predicted: {len(matches_log)}")
    print()
    print(f"Model: player Elo = 1000 + bracket*200, team strength = min + {ALPHA}*(max-min), scale = {SCALE}")
    print(f"Per-match split: 24 points × win_prob → predicted score for each team")


if __name__ == "__main__":
    main()
