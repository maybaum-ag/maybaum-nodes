# Submit nodes hand a video node's work to jobs.py and finish at once. «Maybaum Fetch Video» loads a finished job.
import functools
import os
import re

from comfy_api.latest import InputImpl, io

from . import jobs
from .nodes_fal import MaybaumFalVideo, MaybaumFalVideoInterpolate, MaybaumFalVideoUpscale
from .nodes_openrouter import MaybaumOpenRouterVideo

SUBMIT_NOTE = " Sends the job and finishes at once, the queue is free again. Follow it in the «Maybaum Jobs» sidebar and load the result with «Maybaum Fetch Video»."


def submit_node(base, provider):
    """A Submit variant of a video node: same inputs, options and checks, but the output is the job."""
    node_id = base.__name__ + "Submit"

    class Submit(base):
        @classmethod
        def define_schema(cls):
            schema = base.define_schema()
            schema.node_id = node_id
            schema.display_name = f"{schema.display_name} (Submit)"
            schema.description += SUBMIT_NOTE
            schema.outputs = [io.String.Output(display_name="job")]
            # Runs without anything connected to its output.
            schema.is_output_node = True
            return schema

        @classmethod
        def execute(cls, **inputs):
            label = jobs.submit(
                node=node_id, provider=provider, alias=inputs["api_key"], model=inputs["model"],
                prompt=inputs.get("prompt"), work=functools.partial(base.work, **inputs),
            )
            return io.NodeOutput(label, ui={"maybaum_cost": [""]})

    Submit.__name__ = Submit.__qualname__ = node_id
    # ComfyUI caches schema values like OUTPUT_NODE and RETURN_TYPES as class attributes the first time it reads them.
    # A subclass would inherit the cache of the video node it is made from, so start with an empty one.
    for klass in io.ComfyNode.__mro__:
        for name, value in vars(klass).items():
            if value is None and re.fullmatch(r"_[A-Z][A-Z_]*", name):
                setattr(Submit, name, None)
    return Submit


MaybaumFalVideoSubmit = submit_node(MaybaumFalVideo, "fal")
MaybaumFalVideoUpscaleSubmit = submit_node(MaybaumFalVideoUpscale, "fal")
MaybaumFalVideoInterpolateSubmit = submit_node(MaybaumFalVideoInterpolate, "fal")
MaybaumOpenRouterVideoSubmit = submit_node(MaybaumOpenRouterVideo, "openrouter")

SUBMIT_NODES = [MaybaumFalVideoSubmit, MaybaumFalVideoUpscaleSubmit, MaybaumFalVideoInterpolateSubmit, MaybaumOpenRouterVideoSubmit]

STATUS_TEXT = {
    "queued": "is waiting for a free slot",
    "running": "is still running",
    "waiting_key": "waits for its API key after a restart",
}


class MaybaumFetchVideo(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MaybaumFetchVideo",
            display_name="Maybaum Fetch Video",
            category="Maybaum",
            description="Loads the result of a finished background job from a Submit node. The list shows finished jobs, newest first.",
            inputs=[io.Combo.Input("job", options=[], tooltip="Filled from the «Maybaum Jobs» sidebar.")],
            outputs=[io.Video.Output(), io.String.Output(display_name="info")],
        )

    @classmethod
    def validate_inputs(cls, job=None):
        # Without a value the frontend sends no job at all, e.g. for a node created before any job finished.
        if not job:
            return "No job selected. Pick a finished job in the «job» list, or use «Add Fetch node» in the «Maybaum Jobs» sidebar."
        found = jobs.find(job)
        if found is None:
            return f"Job '{job}' is not in the job list. Pick a finished job in the «job» list."
        if found["status"] in STATUS_TEXT:
            return f"Job '{found['label']}' {STATUS_TEXT[found['status']]}. Run again once the «Maybaum Jobs» sidebar shows it as done."
        if found["status"] != "done":
            return f"Job '{found['label']}' has no result ({found['status']}): {found['error']}"
        if not os.path.exists(jobs.file_path(found)):
            return f"The result of job '{found['label']}' is no longer at output/{jobs.SUBFOLDER}/{found['file']}. It was moved or deleted."
        return True

    @classmethod
    def fingerprint_inputs(cls, job=None):
        # Runs again once the job finishes or its file changes.
        found = jobs.find(job)
        if found is None or found["status"] != "done":
            return None if found is None else found["status"]
        path = jobs.file_path(found)
        return f"{found['status']}:{os.path.getmtime(path) if os.path.exists(path) else 0}"

    @classmethod
    def execute(cls, job):
        found = jobs.find(job)
        return io.NodeOutput(InputImpl.VideoFromFile(jobs.file_path(found)), found["info"])
