# Padel Americano Scheduler

## Files

- `players.csv` — roster: `name, bracket, with_alyona`
- `config.yaml` — courts, rounds, balance tolerance, mixing rules
- `scheduler.py` — generates `schedule.json`
- `schedule.html` — private viewer (shows bracket levels & team sums)
- `schedule_public.html` — public viewer for GitHub Pages (no bracket info)
- `comics.png` — image shown in the comics overlay

## CSV format

```
name,bracket,with_alyona
Alex K, 2, +
Danil, 3, -
```

- `bracket` is 1 (weakest) … 5 (strongest)
- `with_alyona`: `+` (or `1`) means this player can be Alyona's teammate; `-` (or `0`) means cannot. Column is optional and defaults to `+`. Affects partnering only — opponents are unconstrained.

## Usage

1. Edit `players.csv` and `config.yaml`.
2. Generate the schedule:
   ```
   python3 scheduler.py
   ```
   Writes `schedule.json`.
3. View. Easiest way:
   ```
   python3 -m http.server 8000
   ```
   - Private: <http://localhost:8000/schedule.html>
   - Public:  <http://localhost:8000/schedule_public.html>

   Either page also accepts a drag-and-dropped `schedule.json` if opened directly via `file://`.

## Comics overlay

`schedule.html` and `schedule_public.html` both include a **📖 Comics** button (top-right of the header). Clicking opens `comics.png` as a centered overlay; click anywhere or press Escape to close. Replace `comics.png` to swap the image.

## Constraints

- **Hard per round:** no repeat partnerships; team-sum gap ≤ `max_team_gap`; teammate bracket diff between `min_within_team_spread` and `max_within_team_spread`; no back-to-back rests; Alyona only partners players marked `+`.
- **Soft (minimized):** repeat opponents; team imbalance.
- **Per-player override:** `player_min_spread` lets specific players (e.g. the lone B5) require a wider partner spread in mixing rounds.
