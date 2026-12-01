# Client QA on a new build: the whole flow, and what we learnt

For an agent picking up client app QA: real iPhones on LambdaTest, driven step by step by Claude testers, ending in a
review page where every problem is circled on its own screenshot and checked before a person sees it.

Client data never goes in this repo. Per-client knowledge (logins, admin paths, what the client's team checks, past
lessons) is in the private bucket: `gs://usersim-bakeoff-347838016394/usersim_sim/client_qa/<client>/knowledge.md` and
`.../<client>/lessons.md`. Read both before every run. Local client files go in `mvp/client_qa/private/` (gitignored).

## 1. The flow, start to finish (about 40 minutes for two phones)

| Step | Command / action | Time |
|---|---|---|
| Build in | `python -m mvp.client_qa.fetch_build "<Bitrise install page URL>"` downloads the .ipa (headless Chromium, since plain HTTP gets 404), checks bundle id / version / build, uploads to LambdaTest, prints `lt://APP…` | ~1.5 min |
| Checklist | Turn the ticket into ids, one line each (e.g. `L1…`, `B1…`, `V1` for design). Keep them in `private/briefs/<ticket>_checklist.json` | 2 min |
| Tester briefs | One brief per phone from `private/briefs/shard_prompt_v3.md` (fill `{PORT}`, `{SHARD}`, `{LOGIN_ENV}`, `{ITEMS}`, `{ITEM_IDS}`, `{RECEIVER_RULE}`) | 2 min |
| Testers | One Claude subagent per phone (model Opus), run in the background, each told to read its brief file | 25–45 min |
| Clips | `python -m mvp.client_qa.clips RUN1 RUN2 [--bucket gs://…/runs/<build>]` | 1 min |
| Page data | `python -m mvp.client_qa.build_review prepare --runs RUN1 RUN2 --out OUT`, then `… finalize --out OUT --assets OUT/assets.json` (runs the publish gate) | 5 min |
| Publish | Copy the page template (index.html of the last review page), publish it as an Artifact with `files`: canvas.json, flows.json, findings.json, one image per screen (the canvas node representatives), `marked/*.jpg`, `clips/*` | 2 min |
| Score | If the client's own testers posted findings for the same build: `python -m mvp.client_qa.score --key ANSWER_KEY.json --runs RUN… --findings OUT/findings.json` | 1 min |
| Write-ups | `python -m mvp.client_qa.session_kit triage …` (Linear-style triage) or `… session …` (group-testing session message); a fix handoff page grouped by root cause | 5 min |

### Starting a phone

    QA_LOGIN_ENV=/root/.usersim/<client>_login.env nohup python3 -m mvp.client_qa.drive serve \
      --app lt://APP… --port 8850 --out mvp/client_qa/private/runs/<build>/<shard> --name "<build> <shard>" \
      --build <client>-<build>-qa --items "S1,B1,…" [--network 4g-lte-poor] > mvp/client_qa/private/serve_8850.log 2>&1 &
    until grep -q session_id mvp/client_qa/private/serve_8850.log; do sleep 10; done

Defaults: iPhone 18 Pro Max, iOS 27 (the device client teams test by hand). Then drive it:
`python3 -m mvp.client_qa.drive PORT look | tap X Y | label "Text" | type "text" | swipe up | back | wait S | mark |
relaunch LANG REGION | note … | quit`.

### Notes are the findings

    note ITEM fail "what happened, quoting the screen" "expected" --on "Exact label" [--with 044 --on2 "Label"] [--clip]

- A fail/confusing note circles the problem on the current screenshot at once: `--on` finds that label in the screen's
  page source (saved with every look) and circles its frame; `--box X1 Y1 X2 Y2` (points) when the list lacks it. No mark,
  no note.
- `--with NNN --on2` makes a side-by-side card for a problem across two screens (a label or number that differs).
- `--clip [BEFORE AFTER]` cuts a 5–20 s clip for what a still can't show (freeze, crash, toast, restart, scroll).
- `note FTUE idea "…"` records first-time-user ideas (no mark needed).
- `note HIDE …` / `note SHOW …` bracket a login done after `mark`, keeping it off the page and out of clips.
- `quit` is refused until every `--items` id has a pass / fail / blocked note.

### The publish gate (mvp/client_qa/gate.py), run inside finalize

Every card must pass before the page or Slack. The card must:
- show the app (not the home screen);
- make the problem visible in its own image;
- be a real defect, judged against the client's checklist in `OUT/brief.txt`;
- have its circle on the named element.

The gate also:
- merges duplicates;
- drops detector flags below 0.7;
- scores each card's confidence from its evidence;
- publishes crashes with their clip, flagged "check by hand", and never hides them.

Everything cut is listed in `OUT/gate.json` with the reason.

### The review page

Flow graph of every distinct screen (perceptual-hash clusters), arrows for each move, problems as numbered markers.

Controls:
- **Arrow keys:** pick the arrow pointing that way; the same key again follows it.
- **↑/↓ after picking a problem:** step through problems, swapping the screen for its marked bug image.
- **Double-click:** enlarges a screen.
- **Fewer/More slider:** confidence threshold.
- **✓/✗:** saved in the page database.
- **Post to Slack:** sends only accepted cards that have a screenshot.

Open bug: if a bug image fails to load, the canvas does not pan to it.

## 2. What we learnt (general; client-specific lessons are in the bucket)

### Device cloud (LambdaTest, real iPhones)
- Test on the newest iPhone/iOS the client's team uses by hand. An old iPhone 15 / iOS 17 crashed the app on a share
  step every time under automation, while the same step worked by hand and under automation on iOS 27. We reported it as
  an app bug and were wrong.
- Appium waits for the app to go idle before every command; a spinner then stalls each command about 5 minutes. The
  driver sets `waitForIdleTimeout 0`.
- `type_into` does not work; tap the field, then `type`. Taps land about 1 s after they are logged.
- Page source is sometimes empty on iOS 27: tap by coordinates (points = small-jpg px × 1.023 on a 440-pt screen).
- Device language/region cannot be set (`language`/`locale` caps are ignored; the phone reports `en_US`; Settings is
  hidden). What works: relaunch the app with iOS launch arguments, `drive relaunch es-ES es_ES` (`-AppleLanguages
  (es-ES) -AppleLocale es_ES`). Verified on Safari and on the client app. The app must be terminated first; a running
  app ignores new arguments. Some apps keep the language they chose at first launch, so test "other region" on a fresh
  session.
- Slow mobile data: `--network 4g-lte-poor` (LambdaTest `networkProfile`; values 2g-gprs-poor … 4g-lte-advanced-good;
  switch mid-session with `updateNetworkProfile=…`). VPN is impossible.
- The plan's phone slots are shared with the client's own testers. Check running sessions first
  (`/mobile-automation/api/v1/org/concurrency`), use one phone when they may be testing, quit the moment you are done.
- A session restart kills phone servers started inside a tester's shell; if a run dies with 0 screens, relaunch it.

### Testing method
- Only checklist items are enforced. Anything you want covered (exploration of headers, meetings, Community, typography)
  must be an item, or testers spend the whole session on the share list and skip it.
- Most of what the client's team catches comes from using the app: the receiving side of shares (needs a second account
  on a second phone), posting and editing in Community (post, check the feed, edit, delete), crashes in heavy screens
  opened repeatedly, the screen after a crash or relaunch. One account and read-only runs miss these.
- A crash seen only under automation is still reported, with its clip, flagged for one check by hand; hiding it missed a
  real crash the client's testers hit.
- Read the latest version of the ticket before writing the checklist; a ticket edited mid-round added a whole point we
  did not test.
- Locale rules matter when judging: Korean uses comma thousands (1,234 is right); Spanish (Spain) uses "16 nov 2024"
  and "5.138". Areas a ticket keeps in English must stay fully English; half-translated is a fail.

### Quality of what reaches a person
- Before the gate: 51 cards, about 7 real. After: 16 cards, 7 accepted by the reviewer (about 50% false positives), 1
  duplicate. Labels from reviewers are saved per build to calibrate the gate.
- A card's title, detail, language and image must describe the same screen: re-check each card against its own image
  before publishing (one model call per card).
- Captions are full sentences (no mid-word cuts). Confidence is scored, never a placeholder.
- Score recall against the client team's own findings for the same build (`score.py`); our first builds saw 2 of 10.

### Speed (one build, Nov 30)
Posted 00:57 → build on LambdaTest 00:59 → briefs 01:00 → (52 min lost to a session restart) → testing 30 min with two
phones in parallel → page 7 min. About 38 minutes end to end without the restart.
