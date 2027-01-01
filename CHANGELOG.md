# Changelog

## 2.0

### A new look
- Every page is redesigned, in dark and light: raised cards, larger art, and one left panel sorted into **My Records** and **Game Data**.
- **Moving background**: the lines of a map sway behind the pages and slowly change shape. Switch it off in Settings.
- **App scaling**: everything fits itself to smaller screens, or pick a size from 80% to 130% in Settings. Edges and pictures stay sharp at every size.
- **Smooth scrolling** everywhere.
- A new app icon in the theme's colour. The desktop and Start menu shortcuts follow the theme too.

### What's New page
- The characters, weapons, artifact sets and team buffs the current game version added, plus unreleased ones when they're switched on in Settings.
- Every talent a new build changes, shown before and after, word by word.
- Liyue's **Enlightenment** buffs and what they give the team.

### Updates
- Record Book looks for a newer version when it opens, and **Settings > Updates** downloads and installs it. Your records are backed up first.
- This works from 2.0 on: to get 2.0 itself, replace the .exe file as before.

### Getting around
- **Back and forward** arrows in the top bar (or Alt + Left / Right, or the mouse's side buttons). Right-click them for the list of places.
- One search for characters, weapons and artifacts in the top bar (Ctrl+F).
- **Undo** (Ctrl+Z) after deleting a run, a character, a goal or a tier list.
- Everything can be used with the keyboard.

### Tier List Maker
- **14 types of lists**: tier list, pyramid, grid, top 9, ranked list, head to head, bracket, Mount Rushmore, keep/trade/cut, blind ranking, alignment chart, quadrant chart, snake draft and face-off.
- Duplicate a picture with Ctrl + drag or a right-click.
- Copy a list to the clipboard or save it as a PNG.

### Characters page
- A page of its own for every character, with tabs for their profile, skills, constellations and your build.
- Filter by **region** and by **team mechanic** (Moonsign, Stellar, Hexerei, Enlightened).
- Switch a kit between its normal and its changed version, with the differences marked.

### Buff/Shred List
- Pick which constellations to compare, for 5-stars and 4-stars, and see what each one adds.
- Sort the list, and filter it by who gets the buff and by team restrictions.
- A side panel shows every line a buff comes from and what else the character gives.
- Corrected buffs, Diona's among them.
- Typing in the search no longer lags.

### Home
- The To Do card fills its space and shows one more goal where it fits.

### Fixes
- The "Failed to remove temporary directory" message after changing the theme is gone.
- Sites are no longer turned away because of an old certificate Windows kept.
- Filtering weapons, artifacts or characters no longer causes an error.
- **Faster startup**, and the .exe is a little over half the size (30 MB instead of 52 MB).

## 1.2.1

### Constellations raise talent levels
- A character's C3 and C5 now add their +3 to the right talent everywhere talents show: Home, the character log, team cards, Edit build and the Characters page. A C6 Nefer shows 6 / 13 / 12, with the raised talents highlighted.
- Talents are saved as base levels (1–10). The talent pickers list the raised numbers and update when the constellation changes.
- Existing data is converted once on the first launch, after a backup (`record_book.backup-before-talents.db`). A raised talent saved above 10 already had the boost in it, so the boost is taken off; 10 or below is taken as the base level.

### Characters page
- **List view** (View: Grid / List): every character's constellation, talents, weapon with refinement, and artifacts, edited right in the row. Click the portrait to open the character's page.
- **Has build** filter: only characters you've filled out a build for.
- The checkmark on logged characters' portraits is gone.

### Search
- Every picker is now a tinted screen with a search bar near the top: start typing and results appear.
- **Signature weapon search** works in every weapon picker as well as the Weapons page: "nefer sig" or "chiori signature" finds their signature weapon. Characters can have more than one (Venti: Elegy for the End and The Daybreak Chronicles), and signatures added later in reruns are picked up automatically.
- Multi-pick searches (artifact sets) keep what's ticked listed, so you can untick it without searching again.

### To Do List
- **Pause / Resume** a goal: a paused goal's materials leave the All Materials list until it's resumed.
- **Inventory** popup with every material, to enter ones that aren't on the summary, plus **Clear all**.
- Goals can include a **constellation** (C1–C6), which raises the right talent goal by 3 (highlighted).
- Words instead of symbols on the buttons. **Remove/Done** asks whether to **subtract the materials** the goal used from your inventory or just remove it.

### Home
- Content timers show an **ENDING SOON** tag with 7 days or less left.
- Banners show the actual wish banner art again. The character portraits remain the fallback.

### Character log
- Sort runs by **Best**, **Date** or **Highest DMG**.

### Database
- **Unreleased artifact sets** are listed, alongside unreleased characters and weapons.
- Text that isn't in English yet gets a rough English translation.
- Unreleased weapons and artifacts show an **UNRELEASED** tag above their effect.

### Buff/Shred List
- Valeriy's buffs are corrected: the C2 cap, A4 amounts per point, the "not in Radiance" condition, and the C6 CRIT buff to Electro DMG taken (+40% CRIT DMG for Stellar-Conduct).

### Fixes
- **End Game**: Imaginarium Theater seasons show again.
- **Faster startup**: about 11 s instead of 15.5 s. The buff scan now runs after the window shows, and each kit is saved as it's scanned.
- The Buff/Shred List opens at once, and To Do only draws when it's on screen.

## 1.2.0

### New pages
- **Home** is now a dashboard:
  - a showcase of your top DPS per element that rotates on its own, with the character's art, build and talents
  - **Support Character Usage**: the teammates you use most in your logged teams
  - the current **banners**, rotating
  - your top **To-Do** goals
  - **Content Timers** for Spiral Abyss, Stygian Onslaught and Imaginarium Theater, with a server choice (America, Europe, Asia, TW/HK/MO)
- **DPS Log**, the former Home page:
  - your logged characters in one column per element, with a moving, starry backdrop in the theme's colour
  - click anywhere in a character's cell to open their character log
- **Tier List Maker**:
  - drag characters, weapons and artifacts into tiers
  - the page scrolls while you drag
  - a picture dropped off the chart goes back to the front of the grid
- **To Do List**, a planner for leveling characters and weapons:
  - every goal lists the materials it still needs, in the game's groups: Mora, EXP and specialty, then boss drops and gems beside mob drops and talent books
  - click any material to enter how many you have. Boss drops open with everything that boss drops, every gem element included (Childe: Hydro, Electro and Cryo).
  - what you have goes to your goals one at a time, in priority order, and leftovers are crafted up a tier (3 → 1) where that covers what a goal still needs (shown with ⚒)
  - drag-and-drop **Reorder** sets the priority
  - an **All Materials** summary and the domains open today
  - **Notes**: a title, text, and pictures of characters, weapons, artifacts or materials
- **End Game**:
  - **Spiral Abyss** floors 9–12
  - **Stygian Onslaught** at Hard, Menacing, Fearless and Dire, with each boss's TLDR from stygian.moe
  - **Imaginarium Theater** seasons, Lunar stages first, with each season's elements
  - LIVE / TESTING tags and corrected schedules
- **Loading screen** while the app starts: everything is loaded before the window appears, so no page pops in or stutters the first time it's opened.

### Navigation
- DPS Log sits above the Buff/Shred List, and the To Do List follows the Tier List Maker.
- A collapsible **LINKS** section above Settings (collapsed by default).

### Themes and look
- Four character themes: **Furina**, **Mavuika**, **Mona** and **Keqing**, listed after the element themes.
- "Default (blue)" is now **Default**.
- Every container has the same rounded top-right and bottom-left corners, and the colours are consistent across pages.
- Small tags and buttons follow the chosen theme everywhere (some stayed light blue).
- Light mode: To Do cards are easier to read.
- Text can be selected and copied anywhere in the app.

### Pages that changed
- **Buff/Shred List**: corrected totals, and totals no longer cut off in fullscreen.
- **Element filters** follow the game's order: Pyro, Hydro, Dendro, Electro, Anemo, Cryo, Geo.
- **Weapons**: each weapon in the grid shows its type's symbol.
- **Character log**:
  - opens much faster (about 70 ms, was about 460 ms)
  - its runs' teammates are evenly spaced and line up from run to run
  - no more sideways scrolling in a small window

### Fixes
- Fixed a crash that could happen at random while a page was loading pictures.
- The Home banner keeps its size after the window is maximized on another page.
- Popups size themselves to what's in them (long boss names and material names were cut off).

### Under the hood
- Unused code removed and the code tidied up.
