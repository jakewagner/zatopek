# Weekly review

Trigger: the athlete says "review the week" (or similar), usually on Sunday evening. Steps:

1. **Pull data** for the Monday to Sunday just finished.
   - Runs: `gc-personal --quiet activities --start-date <Mon> --end-date <Sun>`
     (distance, time, average heart rate, time in zones).
   - Recovery: `hrv-summaries`, `sleep-summaries` and `body-battery` for the week.
2. **Compare to the plan** (`plans/<week>.md`): sessions done, missed or moved; km planned
   against actual; easy runs over the heart rate cap; quality paces against targets.
3. **Write the log** in `log/YYYY-MM.md`: a table of sessions plus a 3 to 5 line summary
   (what went well, what to watch).
4. **Ask the athlete** two or three quick questions: niggles or pain, energy, and anything
   coming up (travel, events, bad weather).
5. **Adjust forward**: edit the next one or two week plans. Cut back if HRV or sleep is trending
   down or there are niggles. Re-check pace and heart rate targets every three to four weeks and
   update `zatopek.toml` when they change.
6. **Push**: `zatopek check` each edited plan, then `zatopek push <plan> --push`
   (and `zatopek calendar <plans> --push` if the athlete uses it). Keep about two weeks scheduled ahead.
7. **Commit** the repo changes with a short message saying what changed and why.
