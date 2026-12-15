# Background jobs: a Submit node hands its work to this service and finishes at once, so the ComfyUI queue is free again.
# Each job runs in its own thread, outside any prompt. The result goes to output/maybaum/<id>.mp4, the list to user/maybaum_jobs.json.
# The list holds no API keys, only the alias. After a restart a job continues once the key for its alias is loaded again.
import json
import logging
import os
import re
import secrets
import threading
import time
from datetime import datetime
from io import BytesIO

from aiohttp import web
from server import PromptServer

import comfy.model_management
import folder_paths
from comfy_api.latest import InputImpl, io

from . import keys, parallel

SUBFOLDER = "maybaum"
ACTIVE = ("queued", "running", "waiting_key")
LIMIT_MAX = 16
# provider -> resume(job) -> (content, describe). Registered by nodes_fal and nodes_openrouter.
resumers = {}
# Jobs running at the same time. The setting «Maybaum > Max parallel jobs» changes it, see web/jobs.js.
limit = 4

_lock = threading.RLock()
_jobs = {}
# Not saved: the work of a queued job and the stop event of a running one.
_work = {}
_stops = {}
_ID = re.compile(r"\[([0-9a-f]{8})\]\s*$")


def video_result(content, describe):
    """NodeOutput of a video node from the file content and describe(video) -> (info, cost)."""
    video = InputImpl.VideoFromFile(BytesIO(content))
    info, cost = describe(video)
    return io.NodeOutput(video, info, ui={"maybaum_cost": [cost]})


def _list_path():
    return os.path.join(folder_paths.get_user_directory(), "maybaum_jobs.json")


def output_dir():
    return os.path.join(folder_paths.get_output_directory(), SUBFOLDER)


def _save():
    path = _list_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(list(_jobs.values()), f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def _load():
    try:
        with open(_list_path(), encoding="utf-8") as f:
            saved = json.load(f)
    except FileNotFoundError:
        return
    except (OSError, ValueError) as e:
        logging.warning(f"[Maybaum] Could not read the job list: {e}")
        return
    for job in saved:
        if job["status"] in ACTIVE:
            if job.get("handle"):
                job.update(status="waiting_key", error="ComfyUI was restarted. The job continues once the key for alias "
                           f"'{job['alias']}' is loaded again via «Manage keys».")
            else:
                job.update(status="aborted", finished=time.time(), error="ComfyUI was restarted before the provider confirmed the job. Check the provider dashboard before running again.")
        _jobs[job["id"]] = job
    _save()


def _update(job_id, **changes):
    with _lock:
        job = _jobs.get(job_id)
        if job is None:
            return
        job.update(changes)
        _save()
        snapshot = dict(job)
    PromptServer.instance.send_sync("maybaum.job", snapshot)


def get(job_id):
    with _lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None


def find(value):
    """The job a Fetch node value names. The value ends in the job id: «... [1a2b3c4d]»."""
    match = _ID.search(value or "")
    return get(match.group(1)) if match else None


def file_path(job):
    return os.path.join(output_dir(), job["file"])


def _short(text, length):
    text = " ".join((text or "").split())
    return text if len(text) <= length else text[: length - 1] + "…"


def submit(node, provider, alias, model, prompt, work):
    """Queues work() -> (content, describe) as a background job. Returns the job's label, which ends in its id."""
    with _lock:
        job_id = secrets.token_hex(4)
        while job_id in _jobs:
            job_id = secrets.token_hex(4)
        now = time.time()
        parts = [f"{datetime.fromtimestamp(now):%d.%m. %H:%M}", model.split("/", 1)[-1]]
        if prompt and prompt.strip():
            parts.append(_short(prompt, 40))
        label = " · ".join(parts) + f" [{job_id}]"
        _jobs[job_id] = {
            "id": job_id, "label": label, "node": node, "provider": provider, "alias": alias, "model": model,
            "status": "queued", "created": now, "started": None, "finished": None,
            "file": None, "info": "", "cost": "", "error": "", "handle": None,
        }
        _work[job_id] = work
        _save()
    _update(job_id)
    _pump()
    return label


def _pump():
    """Starts queued jobs, oldest first, while fewer than limit run."""
    with _lock:
        running = sum(1 for job in _jobs.values() if job["status"] == "running")
        for job in sorted((j for j in _jobs.values() if j["status"] == "queued"), key=lambda j: j["created"]):
            if running >= limit:
                break
            running += 1
            _stops[job["id"]] = threading.Event()
            job.update(status="running", started=job["started"] or time.time(), error="")
            threading.Thread(target=_run, args=(job["id"],), name=f"maybaum-job-{job['id']}", daemon=True).start()
        _save()
        snapshots = [dict(j) for j in _jobs.values() if j["status"] == "running"]
    for snapshot in snapshots:
        PromptServer.instance.send_sync("maybaum.job", snapshot)


def _run(job_id):
    with _lock:
        work = _work.pop(job_id)
        stop = _stops[job_id]
        provider = _jobs[job_id]["provider"]
    parallel.background(stop, lambda handle: _update(job_id, handle=handle))
    try:
        content, describe = work()
        os.makedirs(output_dir(), exist_ok=True)
        name = f"{job_id}.mp4"
        with open(os.path.join(output_dir(), name), "wb") as f:
            f.write(content)
        info, cost = describe(InputImpl.VideoFromFile(os.path.join(output_dir(), name)))
        _update(job_id, status="done", finished=time.time(), file=name, info=info, cost=cost)
    except comfy.model_management.InterruptProcessingException:
        note = " OpenRouter offers no cancel: the job may still run there and be billed." if provider == "openrouter" else ""
        _update(job_id, status="cancelled", finished=time.time(), error="Cancelled." + note)
    except Exception as e:
        logging.exception(f"[Maybaum] Job {job_id} failed")
        _update(job_id, status="failed", finished=time.time(), error=str(e))
    finally:
        with _lock:
            _stops.pop(job_id, None)
        _pump()


def cancel(job_id):
    with _lock:
        job = _jobs.get(job_id)
        if job is None:
            return
        if job["status"] in ("queued", "waiting_key"):
            _work.pop(job_id, None)
            note = " It may still run at the provider and be billed." if job["status"] == "waiting_key" else ""
            _update(job_id, status="cancelled", finished=time.time(), error="Cancelled." + note)
        elif job["status"] == "running":
            _stops[job_id].set()


def remove(job_id):
    """Removes a finished job from the list. Its file stays in the output folder."""
    with _lock:
        job = _jobs.get(job_id)
        if job is None or job["status"] in ACTIVE:
            return False
        del _jobs[job_id]
        _save()
    PromptServer.instance.send_sync("maybaum.job", {"id": job_id, "removed": True})
    return True


def _key_added(provider, alias):
    """Continues jobs that waited for this key after a restart."""
    with _lock:
        waiting = [j for j in _jobs.values() if j["status"] == "waiting_key" and j["provider"] == provider and j["alias"] == alias]
        for job in waiting:
            snapshot = dict(job)
            _work[job["id"]] = lambda snapshot=snapshot: resumers[provider](snapshot)
            job.update(status="queued", error="")
    for job in waiting:
        _update(job["id"])
    _pump()


keys.listeners.append(_key_added)
_load()

routes = PromptServer.instance.routes


@routes.get("/maybaum/jobs")
async def list_jobs(request):
    with _lock:
        items = sorted((dict(j) for j in _jobs.values()), key=lambda j: j["created"], reverse=True)
    return web.json_response(items)


@routes.post("/maybaum/jobs/{job_id}/cancel")
async def cancel_job(request):
    cancel(request.match_info["job_id"])
    return web.json_response(get(request.match_info["job_id"]))


@routes.delete("/maybaum/jobs/{job_id}")
async def remove_job(request):
    if not remove(request.match_info["job_id"]):
        return web.json_response({"error": "Only finished jobs can be removed."}, status=400)
    return web.json_response({"removed": True})


@routes.post("/maybaum/jobs/limit")
async def set_limit(request):
    global limit
    data = await request.json()
    try:
        limit = max(1, min(LIMIT_MAX, int(data.get("limit", 4))))
    except (TypeError, ValueError):
        return web.json_response({"error": "limit must be a number."}, status=400)
    _pump()
    return web.json_response({"limit": limit})
