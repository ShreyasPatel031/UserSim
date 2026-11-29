"""Draft the two documents a client QA round needs, in the client's own house style.

    # 1. the group user-testing session message (+ one reply template per group), from the ticket for the new build
    python -m mvp.client_qa.session_kit session --ticket TICKET.md --build 4255 [--context CONTEXT.md] --out session.md

    # 2. the Linear-style triage write-up ("Bugs/Engineering" / "UX and design changes"), from a QA run's published findings
    python -m mvp.client_qa.session_kit triage --findings OUT/findings.json [--gate OUT/gate.json] [--results results.md]
           --ticket "ENG-838" [--page URL] --out triage.md

Style comes from the client's real documents, kept private (never in git): mvp/client_qa/private/briefs/examples/
  session_message_*.md   a real session message with both groups' steps and reply templates
  triage_*.md            a real Linear triage write-up
CONTEXT.md is anything the model must not invent: tester names and Slack handles, sharing groups, the area split between
groups, device notes. Without it, names are left as placeholders. The drafts are for a person to check and post; this
tool never posts anything.
"""
from __future__ import annotations

import argparse
import glob
import json
import os

EX = os.path.join(os.path.dirname(__file__), "private", "briefs", "examples")

SESSION_RULES = """Write the Slack message that starts a group user-testing session for a new build, in exactly the house style of
the example (same sections, order, tone, bullet and numbering style, emoji shortcodes, length):
1. One opening line asking testers to explore naturally, screen record, and post anything off/confusing/broken in the thread
   (screenshot + what you expected); then setup bullets (e.g. VPN or LTE).
2. "New since build N:" 4-6 bullets: only NEW features or changed behaviour a tester should go and try (not bug fixes),
   each in plain words with where to find it (button names in quotes, menu paths with ⋯ and →). Derive them from ticket
   items marked done/added/updated; skip items marked not needed, deferred or saved for later. Fixed bugs are not listed
   here; fold a check for each into the step of the group whose area it is in.
3. Sharing groups and the per-group areas, copied from the context (never invent people; use @Name placeholders if absent).
4. For each group: numbered steps (reinstall build, toggles, log in with the right account, post forum username, follow
   your group, then one sub-step per feature to exercise with the exact entry point, including every new path from step 2,
   then "Send some as DMs, some to a group chat with your sharing group, and at least one to 2+ chats at once" when
   sharing is involved, then a Community post check, then opening received cards and tapping every button, then "use the GROUP X reply template").
   Each new change must be exercised by at least one group.
5. One reply template per group, each item its own bullet: "Shared to my sharing group" = that group's items; "Received and
   tapped every button on" = the other group's items; then :ladybug: Bugs, :art: UI issues, :thought_balloon: Overall thoughts, each with an empty bullet.
Output only the message, as Slack-ready markdown. Separate the templates from the message with a line '---'."""

TRIAGE_RULES = """Write the engineering triage write-up for this QA round, in exactly the house style of the example:
- Header lines: "Original ticket: <ticket>" and the testing link given (the review page).
- "Bugs/Engineering": wrong behaviour, broken controls, wrong data, crashes that were reproduced.
- "UX and design changes": visual inconsistencies, copy/labels, layout, confusing flows; group related bullets under a parent
  bullet the way the example groups "Toolkit sharing".
- Each bullet: one plain sentence saying what is wrong and where (quote exact on-screen text), then the evidence link
  ([screenshot](url)) in brackets like the example's tester links, then "→ <suggested fix>" when the fix is obvious, then
  " - TODO" as the status (the engineer replaces it with FIXED / DONE / Not needed / Saving for next version).
- Merge findings that are the same problem. Never add a problem that is not in the findings. Keep the client's words where
  the finding quotes them.
- A section "Not reproduced by hand yet" listing held items (e.g. crashes seen only under automation), each saying why it is held.
- A section "First-time user" with the testers' FTUE ideas (things hard to find, things they wished they could do), one bullet each,
  merged when the same, with " - TODO".
- A last section "Checklist results" with one line per checklist item: id, pass / fail / blocked, and a few words.
Output only the write-up, Slack/Linear-ready markdown."""


def _examples(kind: str) -> str:
    out = []
    for p in sorted(glob.glob(os.path.join(EX, kind + "_*.md"))):
        out.append(f"=== EXAMPLE ({os.path.basename(p)}) ===\n" + open(p).read())
    return "\n\n".join(out)


def _ask(system: str, user: str, max_tokens: int = 12000) -> str:
    import mvp.client_qa.detect_eval as d
    cl = d.client()
    with cl.messages.stream(model=d.MODEL, max_tokens=max_tokens, system=system, output_config={"effort": "medium"},
                            messages=[{"role": "user", "content": user}]) as s:
        m = s.get_final_message()
    return "".join(b.text for b in m.content if b.type == "text").strip()


def session(ticket: str, build: str, context: str = "", examples: bool = True) -> str:
    ex = _examples("session_message") if examples else ""
    user = ((ex + "\n\n") if ex else "") + f"=== TICKET / PREVIOUS ROUND TRIAGE ===\n{ticket}\n\n=== CONTEXT (people, groups, areas, devices) ===\n" + \
           (context or "(none given: use placeholders)") + f"\n\n=== TASK ===\nDraft the session message and reply templates for build {build}."
    return _ask("You write QA session briefs for a mobile app team. " + SESSION_RULES, user)


def triage(findings: list, ticket: str, page: str = "", gate: dict | None = None, results: str = "", ideas: list | None = None) -> str:
    lines = []
    for f in findings:
        url = (page.rstrip("/") + "#" + f["id"]) if page else ""
        lines.append(f"- [{f['type']}] {f['title']}. {f.get('detail', '')} (flow {f['flow']}; screenshot: {url or f.get('marked_img', '')})")
    held = "\n".join(f"- {h['title']}: {h['reason']}" for h in (gate or {}).get("held", []))
    user = _examples("triage") + f"\n\n=== TICKET ===\n{ticket}\n=== REVIEW PAGE ===\n{page}\n\n=== PUBLISHED FINDINGS ===\n" + \
        "\n".join(lines) + f"\n\n=== HELD (not published) ===\n{held or '(none)'}\n\n=== FIRST-TIME-USER IDEAS ===\n" + ("\n".join("- " + x for x in ideas or []) or "(none)") + \
        f"\n\n=== CHECKLIST RESULTS ===\n{results or '(none given)'}"
    return _ask("You turn QA findings into an engineering triage write-up. " + TRIAGE_RULES, user)


def main() -> None:
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("session"); s.add_argument("--ticket", required=True); s.add_argument("--build", required=True)
    s.add_argument("--context", default=""); s.add_argument("--no-examples", action="store_true"); s.add_argument("--out", required=True)
    t = sub.add_parser("triage"); t.add_argument("--findings", required=True); t.add_argument("--gate", default="")
    t.add_argument("--results", default=""); t.add_argument("--ticket", required=True); t.add_argument("--page", default="")
    t.add_argument("--runs", nargs="*", default=[], help="run folders: their `note FTUE idea` notes go in the First-time user section")
    t.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.cmd == "session":
        txt = session(open(a.ticket).read(), a.build, open(a.context).read() if a.context else "", not a.no_examples)
    else:
        ideas = [json.loads(l)["what"] for r in a.runs for l in open(os.path.join(r, "log.jsonl"))
                 if '"kind": "note"' in l and json.loads(l).get("item") == "FTUE"]
        txt = triage(json.load(open(a.findings)), a.ticket, a.page, json.load(open(a.gate)) if a.gate else None,
                     open(a.results).read() if a.results else "", ideas)
    open(a.out, "w").write(txt + "\n")
    print(f"wrote {a.out} ({len(txt)} chars)")


if __name__ == "__main__":
    main()
