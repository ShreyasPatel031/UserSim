# IPRoyal rotation enabled (operator directive)

**Policy:** fleet IP/proxy rotation always allowed (not gated on LIVE_PRIORITY_HOLD).

**Code:** `fleet_optimize.env` → `PH_IPROYAL_ROTATE_ON_BLOCK=1`, `PH_IPROYAL_ROTATE_ON_RECREATE=1`.

**Fleet:** pgql/reuse republish; roll **13/26/28/32** with new strategy; stall ACK `23012633060346509`. Agent-side `ph_iproyal_rotate_slot` needs `secrets/iproyal.pool` (missing here); VMs pick up rotate-on-block via supervisor.