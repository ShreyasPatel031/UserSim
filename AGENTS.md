# Agent notes (UserSim)

Before connecting or starting a study, read:

- **[docs/mcp/CONFIG.md](docs/mcp/CONFIG.md)** — runtime settings in `mvp/sim_mcp/limits.json` (PR to main, no approval needed)
- **[docs/mcp/OPERATIONS.md](docs/mcp/OPERATIONS.md)** — deploy (merge main), secrets (`gcloud`), health checks
- **[docs/mcp/README.md](docs/mcp/README.md)** — **For client agents** (public MCP URL, no token, no local engine or secrets)
- **[docs/E2E_TEST.md](docs/E2E_TEST.md)** — full study only: target + 2 competitors, 6 personas, 6 tasks, 108 cells, comparison report

## Rule for every agent: one QA toolset and one shared lessons base (Shreyas, Dec 1 2026)

Shreyas: "all claude agents should be running same thing".
- Every Claude agent that tests a client app on real devices uses the Atelier QA MCP tools (`qa_*`, served at
  `https://atelier-sim.com/mcp?key=<key>` from the /qa dashboard): the same tools the client's own Claude uses.
  Internal agents use the internal test account's key; it is never committed.
- Lessons are shared and split in two:
  - device cloud (true for every customer): `gs://usersim-bakeoff-347838016394/usersim_sim/client_qa/_platform/lessons.md`
  - per app: `gs://usersim-bakeoff-347838016394/usersim_sim/client_qa/<client>/lessons.md`
  `qa_playbook` returns both before every run. After every run, add what was learned with `qa_learn`
  (scope `device` or `app`). Credentials, client chat and internal evaluations never go in these files.
- The LambdaTest plan runs one phone at a time: check `live_phones` in `qa_overview` before starting, and `qa_finish` as
  soon as a run is done, so a client is never queued behind an internal run.
