#!/usr/bin/env python3
"""Per-slot IPRoyal purl assignments (rotate egress IP on block / VM restart)."""
from __future__ import annotations

import json
import os
import sys
import urllib.parse as up
from pathlib import Path


def _root() -> Path:
    return Path(os.environ.get("PACE_REPO_ROOT", Path(__file__).resolve().parents[2]))


def art_dir() -> Path:
    run = os.environ.get("PACE_FLEET_RUN_ID", "").lower()
    if not run:
        p = _root() / "results/ph_fleet_full/latest_run.txt"
        if p.is_file():
            run = p.read_text().strip().lower()
    return Path(os.environ.get("FLEET_ART", _root() / f"results/ph_fleet_full/{run}"))


def assign_path() -> Path:
    return art_dir() / "iproyal_assignments.json"


def pool_path() -> Path:
    root = _root()
    p = Path(os.environ.get("PACE_IPROYAL_POOL", root / "secrets/iproyal.pool"))
    return p if p.is_absolute() else root / p


def pool_lines(root: Path, pool: Path) -> list[str]:
    lines = [
        ln.strip()
        for ln in pool.read_text().splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    out = []
    for ln in lines:
        out.append(ln if ln.startswith("/") else str(root / ln))
    return out


def purl_host(purl: Path) -> str:
    u = up.urlparse(purl.read_text().strip())
    return u.hostname or ""


def _subnet24(host: str) -> str:
    if not host:
        return ""
    parts = host.split(".")
    if len(parts) != 4:
        return ""
    return ".".join(parts[:3])


def _avoid_same_subnet(reason: str) -> bool:
    if os.environ.get("IPROYAL_AVOID_SAME_SUBNET", "").strip().lower() in ("1", "true", "yes"):
        return True
    r = (reason or "").lower()
    return any(x in r for x in ("cf_wall", "wall", "block", "recreate", "subnet", "sustained"))


def _prefix16_blocked(st: dict, host: str) -> bool:
    """State quarantine of a /16 (quarantine_prefix16: {\"31.169\": \"2026-12-30T00:00:00Z\"})."""
    if not host:
        return False
    from datetime import datetime, timezone

    for prefix, until in (st.get("quarantine_prefix16") or {}).items():
        pre = (prefix or "").strip().rstrip(".")
        if not pre:
            continue
        octets = pre.split(".")
        if len(octets) == 2:
            ok = host.startswith(pre + ".")
        elif len(octets) == 3:
            ok = _subnet24(host) == pre
        else:
            ok = host == pre
        if not ok:
            continue
        try:
            t = datetime.fromisoformat(until.replace("Z", "+00:00"))
            if datetime.now(timezone.utc) < t:
                return True
            del st["quarantine_prefix16"][prefix]
        except Exception:
            return True
    return False


def _subnet_blocked(st: dict, host: str) -> bool:
    """Optional quarantine of whole /24 (IPROYAL_QUARANTINE_SUBNETS=31.169.85)."""
    if _prefix16_blocked(st, host):
        return True
    sn = _subnet24(host)
    if not sn:
        return False
    raw = os.environ.get("IPROYAL_QUARANTINE_SUBNETS", "")
    for prefix in raw.split(","):
        prefix = prefix.strip()
        if prefix and sn == prefix:
            return True
    until = (st.get("quarantine_subnets") or {}).get(sn)
    if not until:
        return False
    from datetime import datetime, timezone

    try:
        t = datetime.fromisoformat(until.replace("Z", "+00:00"))
        if datetime.now(timezone.utc) < t:
            return True
        del st["quarantine_subnets"][sn]
    except Exception:
        pass
    return False


def load_state() -> dict:
    ap = assign_path()
    if ap.is_file():
        return json.loads(ap.read_text())
    return {"slots": {}, "quarantine_hosts": {}, "version": 1}


def _host_quarantined(st: dict, host: str) -> bool:
    if not host:
        return False
    from datetime import datetime, timezone

    until = (st.get("quarantine_hosts") or {}).get(host)
    if not until:
        return False
    try:
        t = datetime.fromisoformat(until.replace("Z", "+00:00"))
        if datetime.now(timezone.utc) < t:
            return True
        del st["quarantine_hosts"][host]
    except Exception:
        pass
    return False


def _quarantine_host(st: dict, host: str, reason: str) -> None:
    if not host:
        return
    sec = float(os.environ.get("IPROYAL_PURL_QUARANTINE_SEC", "3600"))
    if "cf" not in reason and "wall" not in reason and "block" not in reason:
        return
    from datetime import datetime, timedelta, timezone

    until = (datetime.now(timezone.utc) + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")
    qh = st.setdefault("quarantine_hosts", {})
    qh[host] = until
    parts = host.split(".")
    if len(parts) == 4 and any(x in reason for x in ("cf", "wall")):
        p16 = f"{parts[0]}.{parts[1]}"
        sec16 = float(os.environ.get("IPROYAL_PREFIX16_QUARANTINE_SEC", "604800"))
        until16 = (datetime.now(timezone.utc) + timedelta(seconds=sec16)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        qp = st.setdefault("quarantine_prefix16", {})
        prev = qp.get(p16)
        if not prev or until16 > prev:
            qp[p16] = until16


def _host_prefix16(host: str) -> str:
    parts = (host or "").split(".")
    return f"{parts[0]}.{parts[1]}" if len(parts) == 4 else ""


def merge_mailbox_assignments(dest: Path, mailbox: Path) -> dict:
    """Bootstrap: apply GCS mailbox assignments without regressing pinned slots off blocked /16."""
    local: dict = {}
    if dest.is_file():
        try:
            local = json.loads(dest.read_text())
        except Exception:
            local = {}
    if not mailbox.is_file():
        return {"ok": False, "reason": "no_mailbox"}
    try:
        remote = json.loads(mailbox.read_text())
    except Exception:
        return {"ok": False, "reason": "bad_mailbox_json"}
    pin_slots = [
        x for x in os.environ.get("FLEET_BOOTSTRAP_PIN_SLOTS", "28").split() if x.strip()
    ]
    reject = {
        p.strip()
        for p in os.environ.get("IPROYAL_BOOTSTRAP_REJECT_PREFIX16", "31.169").split(",")
        if p.strip()
    }
    out = json.loads(json.dumps(remote))
    merged_slots = dict(out.get("slots") or {})
    local_slots = local.get("slots") or {}
    kept: list[str] = []
    for slot in pin_slots:
        loc = local_slots.get(slot)
        rem = merged_slots.get(slot)
        loc_h = (loc or {}).get("host", "")
        rem_h = (rem or {}).get("host", "")
        rem_bad = _host_prefix16(rem_h) in reject
        loc_ok = bool(loc_h) and _host_prefix16(loc_h) not in reject
        if rem_bad and loc_ok:
            merged_slots[slot] = loc
            kept.append(slot)
        elif rem_bad and not loc_ok:
            root = _root()
            lines = pool_lines(root, pool_path())
            for p in _fi_purls(root, lines):
                h = purl_host(Path(p))
                if not h or _host_prefix16(h) in reject:
                    continue
                if _subnet_blocked(out, h):
                    continue
                gen = int((rem or {}).get("gen") or 0) + 1
                merged_slots[slot] = {
                    "purl": p,
                    "host": h,
                    "gen": gen,
                    "last_reason": "bootstrap_reject_prefix16",
                }
                kept.append(f"{slot}:repin")
                break
    out["slots"] = merged_slots
    qp = dict(out.get("quarantine_prefix16") or {})
    for k, v in (local.get("quarantine_prefix16") or {}).items():
        if k not in qp or (v or "") > (qp.get(k) or ""):
            qp[k] = v
    if reject:
        from datetime import datetime, timedelta, timezone

        until = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for p in reject:
            if p not in qp or until > (qp.get(p) or ""):
                qp[p] = until
    if qp:
        out["quarantine_prefix16"] = qp
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=2) + "\n")
    return {
        "ok": True,
        "kept_local_slots": kept,
        "slot28_host": (merged_slots.get("28") or {}).get("host"),
    }


def save_state(st: dict) -> None:
    ap = assign_path()
    ap.parent.mkdir(parents=True, exist_ok=True)
    ap.write_text(json.dumps(st, indent=2) + "\n")


def init_from_pool() -> dict:
    root = _root()
    pool = pool_path()
    st = load_state()
    if not pool.is_file():
        return st
    lines = pool_lines(root, pool)
    slots_tsv = art_dir() / "slots.tsv"
    if slots_tsv.is_file():
        for ln in slots_tsv.read_text().splitlines():
            parts = ln.split("\t")
            if not parts or not parts[0].isdigit():
                continue
            slot = parts[0]
            if slot not in st["slots"]:
                idx = int(slot) - 1
                if 0 <= idx < len(lines):
                    p = lines[idx]
                    st["slots"][slot] = {
                        "purl": p,
                        "host": purl_host(Path(p)),
                        "gen": 0,
                    }
    save_state(st)
    return st


def get_purl_abs(slot: int | str) -> str:
    root = _root()
    st = init_from_pool()
    slot = str(slot)
    sl = st["slots"].get(slot)
    if sl and Path(sl["purl"]).is_file():
        return sl["purl"]
    if slot in live_slots():
        rebalance()
        sl = load_state()["slots"].get(slot)
        if sl and Path(sl["purl"]).is_file():
            return sl["purl"]
    lines = pool_lines(root, pool_path())
    idx = int(slot) - 1
    if 0 <= idx < len(lines):
        return lines[idx]
    return os.environ.get("PACE_PROXY_FILE", str(root / "secrets/iproyal.purl"))


def _fi_purls(root: Path, lines: list[str]) -> list[str]:
    spain = str((root / "secrets/iproyal.purl").resolve())
    return [p for p in lines if Path(p).resolve() != Path(spain).resolve() and "iproyal_fi_" in p]


def live_slots() -> set[str]:
    """Slots in slots.tsv (VMs that exist). Deleted slots must not hold IPs."""
    p = art_dir() / "slots.tsv"
    if not p.is_file():
        return set()
    return {ln.split("\t", 1)[0] for ln in p.read_text().splitlines() if ln[:1].isdigit()}


def pick_next_purl(
    slot: str, current: str, lines: list[str], reason: str = ""
) -> str | None:
    fi = _fi_purls(_root(), lines)
    if not fi:
        return None
    st = load_state()
    live = live_slots()
    used = {
        (st["slots"].get(s) or {}).get("host", "")
        for s in st["slots"]
        if s != slot and (not live or s in live)
    }
    used.discard("")
    ordered = fi
    if current in ordered:
        i = ordered.index(current)
        candidates = ordered[i + 1 :] + ordered[: i + 1]
    else:
        candidates = ordered
    cur_h = purl_host(Path(current))
    avoid_sn = _subnet24(cur_h) if _avoid_same_subnet(reason) else ""
    st = load_state()
    for p in candidates:
        if p == current:
            continue
        h = purl_host(Path(p))
        if avoid_sn and _subnet24(h) == avoid_sn:
            continue
        if h and h not in used and not _host_quarantined(st, h) and not _subnet_blocked(st, h):
            return p
    return None


def pick_next_purl_ring(current: str, lines: list[str], reason: str = "") -> str | None:
    """Next Finland purl in pool ring (used when every host is assigned — swap on rotate)."""
    fi = _fi_purls(_root(), lines)
    if not fi:
        return None
    if current not in fi:
        return fi[0] if fi[0] != current else (fi[1] if len(fi) > 1 else None)
    i = fi.index(current)
    cur_h = purl_host(Path(current))
    avoid_sn = _subnet24(cur_h) if _avoid_same_subnet(reason) else ""
    st = load_state()
    for p in fi[i + 1 :] + fi[: i + 1]:
        if p == current:
            continue
        h = purl_host(Path(p))
        if avoid_sn and _subnet24(h) == avoid_sn:
            continue
        if not _host_quarantined(st, h) and not _subnet_blocked(st, h):
            return p
    return None


def protected_slots() -> set[str]:
    raw = os.environ.get("FLEET_IPROYAL_NEVER_ROTATE_SLOTS", "").split()
    if raw and any(raw):
        return {x for x in raw if x}
    live = os.environ.get("FLEET_LIVE_SLOTS", "39").split()
    up = os.environ.get("FLEET_UPVOTE_SLOTS", "9 27 38").split()
    pin = os.environ.get("FLEET_POOL_B_PINNED_SLOTS", "32 40 42 44 45").split()
    return {x for x in live + up + pin if x}


def slot_for_host(st: dict, host: str, skip: str) -> str | None:
    prot = protected_slots()
    for s, sl in (st.get("slots") or {}).items():
        if s == skip:
            continue
        if skip not in prot and s in prot:
            continue
        if (sl or {}).get("host") == host:
            return s
    return None


def rebalance() -> dict:
    """Give every live slot its own IP: keep the current one when unique, else move to a free one."""
    root = _root()
    lines = pool_lines(root, pool_path())
    fi = _fi_purls(root, lines)
    st = init_from_pool()
    live = sorted(live_slots(), key=int)
    for s in list(st["slots"]):
        if s not in live:
            del st["slots"][s]
    taken: dict[str, str] = {}
    moved = []
    need = []
    for s in live:
        sl = st["slots"].get(s) or {}
        h = sl.get("host", "")
        if h and h not in taken and Path(sl.get("purl", "")).is_file():
            taken[h] = s
        else:
            need.append(s)
    free = [p for p in fi if purl_host(Path(p)) not in taken]
    from datetime import datetime, timezone

    for s in need:
        if not free:
            break
        p = free.pop(0)
        h = purl_host(Path(p))
        old = (st["slots"].get(s) or {}).get("host", "")
        st["slots"][s] = {
            "purl": p,
            "host": h,
            "gen": int((st["slots"].get(s) or {}).get("gen") or 0) + 1,
            "last_reason": "rebalance_unique",
            "last_rotate_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        taken[h] = s
        moved.append(
            {
                "slot": s,
                "from_host": old,
                "to_host": h,
                "reason": "rebalance_unique",
                "gen": st["slots"][s]["gen"],
                "utc": st["slots"][s]["last_rotate_utc"],
            }
        )
    save_state(st)
    if moved:
        try:
            from ph_iproyal_rotate_audit import append_row, row_from_rebalance_move

            for m in moved:
                append_row(row_from_rebalance_move(m), flush_gcs=False)
            from ph_iproyal_rotate_audit import flush_mirror_to_gcs

            flush_mirror_to_gcs()
        except Exception:
            pass
    return {
        "live": len(live),
        "unique_hosts": len(taken),
        "moved": moved,
        "free_ips": [purl_host(Path(p)) for p in free],
    }


def rotate_cooldown_ok(slot: str, sec: float | None = None) -> bool:
    if sec is None:
        sec = float(os.environ.get("IPROYAL_ROTATE_COOLDOWN_SEC", "300"))
    st = load_state()
    sl = st["slots"].get(slot) or {}
    import datetime as _dt

    last = sl.get("last_rotate_utc")
    if not last:
        return True
    try:
        t = _dt.datetime.fromisoformat(last.replace("Z", "+00:00"))
        return (_dt.datetime.now(_dt.timezone.utc) - t).total_seconds() >= sec
    except Exception:
        return True


def rotate(slot: int | str, reason: str = "block") -> dict:
    root = _root()
    slot = str(slot)
    if slot in protected_slots():
        return {"ok": False, "reason": "pinned_slot", "slot": slot}
    if not rotate_cooldown_ok(slot):
        return {"ok": False, "reason": "rotate_cooldown", "slot": slot}
    pool = pool_path()
    lines = pool_lines(root, pool)
    st = init_from_pool()
    cur = (st["slots"].get(slot) or {}).get("purl") or get_purl_abs(slot)
    cur_h = purl_host(Path(cur))
    _quarantine_host(st, cur_h, reason)
    nxt = pick_next_purl(slot, cur, lines, reason)
    if not nxt or nxt == cur:
        nxt = pick_next_purl_ring(cur, lines, reason)
    if not nxt or nxt == cur:
        return {"ok": False, "reason": "no_alternate_ip", "slot": slot, "host": purl_host(Path(cur))}
    gen = int((st["slots"].get(slot) or {}).get("gen") or 0) + 1
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    nxt_h = purl_host(Path(nxt))
    other = slot_for_host(st, nxt_h, slot) if nxt_h else None
    if other:
        ogen = int((st["slots"].get(other) or {}).get("gen") or 0) + 1
        st["slots"][other] = {
            "purl": cur,
            "host": purl_host(Path(cur)),
            "gen": ogen,
            "last_reason": f"swap_from_{slot}",
            "last_rotate_utc": now,
        }
    st["slots"][slot] = {
        "purl": nxt,
        "host": nxt_h,
        "gen": gen,
        "last_reason": reason,
        "last_rotate_utc": now,
    }
    save_state(st)
    out = {
        "ok": True,
        "slot": slot,
        "from": cur,
        "to": nxt,
        "from_host": purl_host(Path(cur)),
        "to_host": st["slots"][slot]["host"],
        "gen": gen,
        "reason": reason,
        "utc": now,
        "swapped_slot": other,
    }
    try:
        from ph_iproyal_rotate_audit import record_rotate_result

        record_rotate_result(out)
    except Exception:
        pass
    return out


def cmd_print(slot: str) -> None:
    print(get_purl_abs(slot))


def cmd_rotate(slot: str, reason: str) -> None:
    print(json.dumps(rotate(slot, reason)))


def cmd_merge_mailbox(dest: str, mailbox: str) -> None:
    print(json.dumps(merge_mailbox_assignments(Path(dest), Path(mailbox))))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: ph_iproyal_assignments.py get|rotate|init [SLOT] [reason]", file=sys.stderr)
        sys.exit(1)
    op = sys.argv[1]
    if op == "init":
        print(json.dumps(init_from_pool(), indent=2))
        raise SystemExit(0)
    if op == "rebalance":
        print(json.dumps(rebalance()))
        raise SystemExit(0)
    if op == "merge-mailbox":
        if len(sys.argv) < 4:
            print("usage: ph_iproyal_assignments.py merge-mailbox DEST MAILBOX.json", file=sys.stderr)
            sys.exit(1)
        cmd_merge_mailbox(sys.argv[2], sys.argv[3])
        raise SystemExit(0)
    if len(sys.argv) < 3:
        print("usage: ph_iproyal_assignments.py get|rotate SLOT [reason]", file=sys.stderr)
        sys.exit(1)
    slot = sys.argv[2]
    if op == "get":
        cmd_print(slot)
    elif op == "rotate":
        cmd_rotate(slot, sys.argv[3] if len(sys.argv) > 3 else "block")
    else:
        sys.exit(2)
