# First-time setup

Run this when the athlete profile in `AGENTS.md` still has `TODO` fields. Do it before any
planning, and do it as a conversation: ask a few questions at a time, not the whole list at once.

## 1. Say what is happening
Tell the athlete this is a one-time setup that takes about ten minutes, and that everything
they tell you is saved as plain text in their own training repo.

## 2. Interview
Ask about:
- the goal race: event, date, distance, and a goal time if they have one;
- recent race results or time trials, with dates;
- current training: runs per week, km per week, longest recent run;
- running background, and whether structured workouts are new to them;
- which days they can train, and anything fixed in their week;
- injury history and anything that hurts now;
- strength or mobility work they already do;
- max and resting heart rate, if they know them;
- the timezone they live in.

If they don't know something, write "unknown" and move on. Don't guess numbers for them.

## 3. Look at their Garmin data
If reading Garmin data is set up, look at the last four to six weeks of activities and a recent
week of sleep and HRV. Use it to check what they told you, and say so when the two disagree.
If Garmin isn't connected yet, tell them what is missing (`reference/garmin-setup.md` has the
steps) and carry on. Setup doesn't depend on it.

## 4. Write it down
- Fill in every field of the athlete profile in `AGENTS.md`, and put today's date in its heading.
  No `TODO` may be left. Use "unknown" or "none" where that is the honest answer.
- In `zatopek.toml`, set `timezone`, and set the heart rate and pace targets to fit this athlete.
  Explain each target in a sentence. If you have too little to go on, set cautious targets and
  say you'll revise them after two weeks of data.

## 5. First week
- Write the first week plan in `plans/` (see `AGENTS.md` for the file name and format).
  Keep it close to what they already do. The first week is for calibration, not progress.
- Check the plan, and fix anything the check reports.
- Show the athlete the week in plain words. Offer to send it to their watch, and only send it
  after they say yes.
- Delete nothing by hand: `plans/EXAMPLE_week.md` can stay as a reference until they ask to remove it.

## 6. Finish
Commit the changes with a short message, then tell the athlete how to work with you from here:
they can ask what's on today, tell you how a run went, or say "review the week" on Sunday.
