# Runs the API nodes in parallel. ComfyUI starts the next node while an async execute waits,
# so the blocking requests run in a thread. The setting «Maybaum > Run API nodes in parallel» switches it, see web/parallel.js.
import asyncio
import contextvars
import functools
import threading

from aiohttp import web
from server import PromptServer

import comfy.model_management

# Until the frontend reports the setting, e.g. for runs via the API without a browser.
enabled = True

# Set when ComfyUI drops the node, e.g. because another node of the prompt failed, or when a background job is cancelled.
# The thread stops at its next check.
_stop = contextvars.ContextVar("maybaum_stop", default=None)
# Background jobs (jobs.py) run outside any prompt. ComfyUI's interrupt is for the running prompt, not for them.
_background = contextvars.ContextVar("maybaum_background", default=False)
_remember = contextvars.ContextVar("maybaum_remember", default=None)


def check_interrupted():
    """Like throw_exception_if_processing_interrupted, but also stops a thread whose node ComfyUI dropped."""
    if not _background.get():
        comfy.model_management.throw_exception_if_processing_interrupted()
    stop = _stop.get()
    if stop is not None and stop.is_set():
        raise comfy.model_management.InterruptProcessingException()


def background(stop, remember):
    """Marks the current thread as a background job: only its own stop event counts."""
    _background.set(True)
    _stop.set(stop)
    _remember.set(remember)


def remember(handle):
    """Stores the provider's reference of a submitted job, so a background job can continue after a restart."""
    sink = _remember.get()
    if sink is not None:
        sink(handle)


def node(execute):
    """Makes a blocking execute async. Parallel: in a thread, ComfyUI runs the next nodes meanwhile.
    Otherwise directly, the workflow waits until the node is done."""

    @functools.wraps(execute)
    async def wrapper(cls, **inputs):
        if not enabled:
            return execute(cls, **inputs)
        stop = threading.Event()
        context = contextvars.copy_context()
        context.run(_stop.set, stop)
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, functools.partial(context.run, execute, cls, **inputs))
        except asyncio.CancelledError:
            stop.set()
            raise

    return wrapper


routes = PromptServer.instance.routes


@routes.post("/maybaum/parallel")
async def set_parallel(request):
    global enabled
    data = await request.json()
    enabled = bool(data.get("enabled", True))
    return web.json_response({"enabled": enabled})
