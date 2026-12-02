# Handoff for a new coding assistant

This project was built with Claude Code up to Day 6 step 2b. Work continues in another tool. **Read these three files before changing anything:**

1. **This file.** It holds the notes that used to live only in Claude Code's private memory.
2. **`PLAN.md`, section 7 "Handoff".** It covers the current state, the file map, how we work, the remaining Day 6 steps (step 3 is next) and the open items. Sections 1–6 hold the business decisions.
3. **`CLAUDE.md`.** These are the rules for writing code: layers, every rule exists once, money in centavos, permissions, tests and git. They apply to any assistant, not only Claude.

## Where things stand (2 Dec 2026)
- Days 1–5 are done, and Day 6 steps 1, 2a and 2b (the front desk and the dashboard) are done.
- 641 tests pass. Run them with `python -m pytest -q`.
- Everything is committed and pushed to `main`.
- **Next: Day 6 step 3:**
  - a loading popup for slow dashboard loads
  - CSV downloads through `app/analytics/export.py`
  - details are in PLAN.md section 7
- After that come step 4 (manager pages), step 5 (admin pages), step 6 (the day check), then Day 7 (design, photos, release and submission).

## Notes that were only in the assistant's memory
- **Links:**
  - GitHub repo (public): https://github.com/Krazyle/FInal-Project-Website (note the capital "I" in FInal)
  - Live site: https://krazyle.pythonanywhere.com
- **PythonAnywhere account:**
  - It's a free Beginner account, with the virtualenv at `~/FInal-Project-Website/.venv`.
  - The web app must be extended every month, using "Run until 1 month from today" on the Web tab. The next deadline is about 24 Dec.
- **Updating the live site:**
  1. Push.
  2. Run `git pull` in a PythonAnywhere Bash console.
  3. Click Reload on the Web tab.
  - Run `python seed.py` there only when the schema or seed data changed, because it wipes the live data. The live site currently needs it.
- **Git:**
  - Use the `main` branch only. It must always work, because the live site pulls from it.
  - The assistant may commit after each finished, checked step, but **must ask before every push**.
  - The user's own edits are committed separately, with messages starting `[manual]`. They're needed for the editor's note, so never mix them into the assistant's commits. Check `git status` before committing.
  - Never commit `.venv`, `instance/`, `__pycache__` or secrets.
- **Consult on limitations:**
  - If something could tie up the single live worker for seconds, or hit another hosting limit, describe it with measured numbers and let the user decide.
  - Already decided: keep year-long views and exports, open the dashboard on "Last 30 days", show a loading popup for long loads, and document the limit in the README.
- **The user reads all the code** and may question it. Prefer conventional patterns, explain your choices, and work in small, reviewable steps. This is a resume piece for a data-analyst role, so put the weight on real SQL and meaningful metrics.
- **Keep token use low:**
  - about 15–25 focused tests per step
  - while working, run only the related tests
  - 4–5 deliberate break checks
  - browser checks by reading page text
  - short reports

## Files outside this repository
- **The prompt log for the submission.** The Claude Code conversations are saved as `.jsonl` files in `C:\Users\kylel\.claude\projects\C--Users-kylel-Desktop-Code-Website\`. Keep them, or export them, before cleaning up Claude Code. Log the conversations in the new tool too.
- **`instance/courts.db`** (the fake data) and **`.venv`** aren't in git. Recreate them with `pip install -r requirements.txt` and `python seed.py`.
- **`.claude/`** (git-ignored) holds only Claude Code's own settings. Nothing in it is needed.
