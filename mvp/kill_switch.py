"""Immediate kill switches for local studies + UserSim GCP VMs (fleet and seed VMs)."""

from __future__ import annotations

import asyncio
import os
from typing import Any


def abandon_local_studies(*, study_id: str | None = None) -> dict[str, Any]:
    """Mark in-memory studies killed and cancel their asyncio tasks."""
    import os
    import traceback

    from mvp.study import STUDIES, STUDY_TASKS, persist_study

    if os.environ.get("MVP_DISABLE_KILL", "").lower() in {"1", "true", "yes"}:
        print(
            "abandon_local_studies skipped (MVP_DISABLE_KILL=1)\n"
            + "".join(traceback.format_stack(limit=8)),
            flush=True,
        )
        return {
            "abandoned": [],
            "gcs_abandoned": [],
            "cancelled_tasks": 0,
            "gcs_abandon_async": False,
            "target_ids": [],
            "skipped": "MVP_DISABLE_KILL",
        }

    # Snapshot targets NOW. A later GCS re-list was racing newly-started studies
    # and writing kill_requested onto them ("Killed by operator" with no click).
    if study_id and study_id in STUDIES:
        targets = [STUDIES[study_id]]
    else:
        targets = list(STUDIES.values())
    target_ids = [s.id for s in targets if getattr(s, "id", None)]
    print(
        f"abandon_local_studies targets={target_ids} study_id={study_id!r}\n"
        + "".join(traceback.format_stack(limit=6)),
        flush=True,
    )

    abandoned: list[str] = []
    cancelled_tasks = 0
    for study in targets:
        study.kill_requested = True
        if study.status in {"running", "pending", "queued"}:
            study.status = "abandoned"
            study.phase = "Killed"
            study.error = "Killed by operator"
            for sess in (study.live_sessions or {}).values():
                if isinstance(sess, dict) and sess.get("status") in {
                    "running",
                    "starting",
                    "pending",
                    "summarizing",
                }:
                    sess["status"] = "killed"
                if isinstance(sess, dict):
                    sess["live_active"] = False
            abandoned.append(study.id)
            try:
                persist_study(study)
            except Exception:
                pass
        task = STUDY_TASKS.pop(study.id, None)
        if task is not None and not task.done():
            task.cancel()
            cancelled_tasks += 1

    # Patch only the snapshotted ids in GCS — never re-list "all running".
    gcs_abandoned: list[str] = []
    try:
        from mvp.gcs_store import abandon_running_studies_in_gcs
        import threading

        ids_for_gcs = list(target_ids)
        if study_id and study_id not in ids_for_gcs:
            ids_for_gcs.append(study_id)

        def _gcs() -> None:
            nonlocal gcs_abandoned
            try:
                gcs_abandoned = abandon_running_studies_in_gcs(study_ids=ids_for_gcs)
            except Exception as exc:  # noqa: BLE001
                print(f"abandon_running_studies_in_gcs failed: {exc!r}", flush=True)

        threading.Thread(target=_gcs, name="gcs-abandon", daemon=True).start()
    except Exception as exc:  # noqa: BLE001
        print(f"abandon_running_studies_in_gcs failed: {exc!r}", flush=True)
    return {
        "abandoned": abandoned,
        "gcs_abandoned": gcs_abandoned,
        "cancelled_tasks": cancelled_tasks,
        "gcs_abandon_async": True,
        "target_ids": target_ids,
    }


def _gcp_project() -> str:
    return (
        os.environ.get("GCP_PROJECT")
        or os.environ.get("GOOGLE_CLOUD_PROJECT")
        or "project-amer-scs-sandbox"
    )


def list_usersim_vms(*, include_seeds: bool = True) -> list[dict[str, str]]:
    """List UserSim-related compute instances (mvp fleet + optional seeds)."""
    try:
        from google.cloud import compute_v1
    except Exception as exc:  # noqa: BLE001
        return [{"name": "", "status": "error", "error": str(exc)[:200]}]

    project = _gcp_project()
    client = compute_v1.InstancesClient()
    out: list[dict[str, str]] = []
    try:
        for zone_path, scoped in client.aggregated_list(project=project):
            zone = zone_path.split("/")[-1] if zone_path else ""
            for inst in scoped.instances or []:
                name = inst.name or ""
                if name.startswith("usersim-mvp-"):
                    kind = "fleet"
                elif include_seeds and (
                    name.startswith("usersim-youtube-seed-")
                    or name.startswith("usersim-signup-seed-")
                    or name.startswith("usersim-mvp-seed")
                ):
                    kind = "seed"
                else:
                    continue
                out.append(
                    {
                        "name": name,
                        "zone": zone,
                        "status": str(inst.status or ""),
                        "kind": kind,
                    }
                )
    except Exception as exc:  # noqa: BLE001
        return [{"name": "", "status": "error", "error": str(exc)[:200]}]
    return out


def delete_vm(name: str, zone: str) -> bool:
    try:
        from google.cloud import compute_v1

        client = compute_v1.InstancesClient()
        op = client.delete(project=_gcp_project(), zone=zone, instance=name)
        # Don't block the HTTP response on full delete — fire and return.
        try:
            op.result(timeout=5)
        except Exception:
            pass
        return True
    except Exception:
        return False


def kill_usersim_vms(*, include_seeds: bool = False) -> dict[str, Any]:
    vms = list_usersim_vms(include_seeds=True)
    deleted: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []
    for vm in vms:
        name = vm.get("name") or ""
        zone = vm.get("zone") or ""
        kind = vm.get("kind") or ""
        if not name or not zone:
            continue
        if kind == "seed" and not include_seeds:
            skipped.append(name)
            continue
        if delete_vm(name, zone):
            deleted.append(name)
        else:
            failed.append(name)
    return {
        "deleted": deleted,
        "skipped_seeds": skipped,
        "failed": failed,
        "include_seeds": include_seeds,
    }


def runtime_status() -> dict[str, Any]:
    from mvp.study import STUDIES

    local_running = [
        {"id": s.id, "status": s.status, "phase": s.phase, "url": s.url}
        for s in STUDIES.values()
        if s.status in {"running", "pending", "queued"}
    ]
    vms = list_usersim_vms(include_seeds=True)
    return {
        "local_studies_running": len(local_running),
        "local_studies": local_running,
        "vms": vms,
        "vm_count": len(vms),
    }


def kill_now(
    *,
    agents: bool = True,
    vms: bool = False,
    seeds: bool = False,
    study_id: str | None = None,
) -> dict[str, Any]:
    """Kill immediately. agents = abandon local studies (cancel their tasks); vms / seeds = delete those VMs."""
    result: dict[str, Any] = {"ok": True}
    if agents:
        result["studies"] = abandon_local_studies(study_id=study_id)
    if vms or seeds:
        result["vms"] = kill_usersim_vms(include_seeds=bool(seeds))
    result["status"] = runtime_status()
    return result


async def kill_now_async(**kwargs: Any) -> dict[str, Any]:
    """Run blocking GCP calls off the event loop."""
    return await asyncio.to_thread(kill_now, **kwargs)
