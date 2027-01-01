# Record Book

Claude Code Project

A desktop companion for **Genshin Impact**: a character, weapon and artifact database in Prydwen's style, a log of your teams' DPS, and planners for leveling, tier lists and endgame content.

Built with Python and PySide6 (Qt) on game data from [Project Amber](https://gi.yatta.moe). Windows, current version **2.0** ([changelog](CHANGELOG.md)).

## Features

### Database
- **Characters**, **Weapons** and **Artifacts**: browse, filter and search everything in the game, with full kits, stats by level, refinements and set bonuses.
- **Characters list view**: every character's constellation, talents, weapon with refinement, and artifacts in rows you can edit in place, with a **Has build** filter.
- **Constellations count**: C3 and C5 add their +3 to the right talent everywhere talents show, highlighted.
- Search understands shorthand (`HT`, `Kazu`, `PJWS`, `Childe`) and signature weapons (`nefer sig`, `venti signature`), in every picker across the app.
- Optional unreleased characters, weapons and artifacts, tagged UNRELEASED, with a rough English translation where the text isn't in English yet. You can also choose your Traveler.

### DPS log
- **DPS Log**: your logged characters in one column per element, ranked by their best DPS. Click one to open their log.
- **Character log**: every run with its date, mode, team (weapons, artifact sets, talents, constellations), total damage and the DPS it works out to. Each mode's highest run is marked, and runs sort by best, date or highest damage. Three modes are tracked:
  - **Spiral Abyss**: 90 seconds, with energy at the start
  - **Stygian Fearless**: 120 seconds, no energy at the start
  - **Stygian Dire**: 120 seconds, no energy at the start

### Tools
- **What's New**: the characters, weapons, artifact sets and team buffs the current game version added, plus unreleased ones when they're switched on in Settings, with every talent a new build changes shown before and after.
- **App scaling**: everything fits itself to smaller screens (a 1920 x 1080 one shows the same layout as 2560 x 1440 at 125%), or pick a size from 80% to 130% in Settings.
- **Updates**: Record Book looks for a newer version when it opens. Settings > Updates downloads it, checks it and restarts; your records are backed up first and stay as they are.
- **Home**: your top DPS per element, the supports you use most, the current banners, your top To-Do goals (today's open domains first) and the endgame timers, tagged ENDING SOON in the last 7 days.
- **Buff/Shred List**: every buff and resistance shred in the game, with totals, filters and the conditions behind each one.
- **Tier List Maker**: drag characters, weapons and artifacts into tiers, or pick one of 13 other types: pyramid, bracket, head to head, blind ranking, quadrant chart and more. Save it as a picture.
- **To Do List**: plan character and weapon levels and talents.
  - Every goal lists the materials it still needs.
  - Enter what you own, in the summary or the full inventory. Materials go to your goals in priority order, one goal at a time, and leftovers are crafted up a tier.
  - Pause a goal to set its materials aside. When a goal is done, remove it and optionally subtract what it used.
  - Shows the domains open today and lets you keep notes with pictures.
- **End Game**: Spiral Abyss floors 9–12, Stygian Onslaught bosses with a TLDR for each, and Imaginarium Theater seasons, with live timers for your server.

### Look
- Dark and light modes.
- Element themes, and character themes (Furina, Mavuika, Mona, Keqing).
- A background of map lines that slowly moves (or stays still, in Settings).
- A loading screen that prepares every page, so nothing stutters the first time it opens.

## Getting started

### The app
Download **Record Book.exe** from the [Releases](../../releases) page and run it. It keeps its data next to itself (see [Your data](#your-data)), so put it in a folder of its own. From 2.0 on it can update itself in Settings > Updates.

### From source
Needs **Python 3.13** or newer.

```bash
pip install -r requirements.txt
```

```bash
python record_book.py
```

### Building the exe

```bash
python build.py
```

This writes `Record Book.exe` (a single file) next to the source, with the app's icon and version. Build files go in `build/`, which is safe to delete.

## Your data

Everything stays on your computer, in the app's folder:

| File | What it holds |
|---|---|
| `record_book.db` | your characters, builds, runs, To Do goals, notes, tier lists and settings |
| `.cache/` | downloaded game data and pictures (downloaded again if deleted) |
| `crash.log` | a trace of what happened before a crash, for bug reports |
| `record_book.backup-before-update.db` | a copy taken just before the last update |
| `record_book.backup-before-talents.db` | a copy taken before 1.2.1 converted saved talents to base levels (safe to delete once you're happy) |

Back up `record_book.db` to keep your logs. It's ignored by git.

## Data sources

- [Project Amber (gi.yatta.moe)](https://gi.yatta.moe): characters, weapons, artifacts, materials, domains and bosses.
- [Lunaris](https://lunaris.moe): Spiral Abyss, Stygian Onslaught and Imaginarium Theater line-ups, and unreleased artifact sets.
- Google Translate: rough English for unreleased text that isn't in English yet.
- [GitHub](https://github.com/ReyLibra/Record-Book/releases): newer versions of Record Book.
- [stygian.moe](https://stygian.moe): the Stygian Onslaught boss TLDRs.
- [Genshin Impact Wiki](https://genshin-impact.fandom.com): banner art.

Record Book is a fan project and isn't affiliated with HoYoverse. Genshin Impact and its art belong to HoYoverse.

## Project layout

| File | What it is |
|---|---|
| `record_book.py` | the main window, navigation and startup |
| `home_page.py`, `dps_log_page.py`, `log_page.py`, `character_page.py`, `database_pages.py` | Home, DPS Log, character log, Characters, Weapons and Artifacts |
| `buffs_page.py`, `buff_scan.py`, `buff_totals.py`, `buffs_data.py` | the Buff/Shred List and how buffs are read from kit text |
| `tier_list_page.py`, `list_types.py`, `todo_page.py`, `endgame_page.py`, `whats_new_page.py` | Tier List Maker, To Do List, End Game, What's New |
| `gamedata.py`, `amber.py`, `net.py`, `materials.py`, `endgame.py`, `unreleased.py`, `kit_changes.py`, `weapon_sources.py` | fetching and reading game data |
| `store.py` | the database |
| `look.py`, `depth.py`, `map_lines.py`, `map_changes.py` | the look: colours, cards, and the moving map lines |
| `nav_panel.py`, `history.py`, `window_frame.py`, `messages.py` | the left panel, back and forward, the window's frame, and the messages with Undo |
| `widgets.py`, `dialogs.py`, `theme.py`, `loading_screen.py`, `settings_dialog.py` | shared widgets, popups, themes, the loading screen and Settings |
| `mechanics.py`, `kit_switch.py` | regions and team mechanics, and the switch between a normal and an updated kit |
| `app_icon.py` | the app's icon, drawn in the theme's colour |
| `shortcuts.py` | gives the desktop and Start menu shortcuts the theme's colour |
| `updates.py` | finds, downloads and installs newer versions |
| `build.py` | builds the exe |
