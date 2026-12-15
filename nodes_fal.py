import time
from io import BytesIO

import requests
import torch

import comfy.utils
from comfy_api.latest import Types, io
from comfy_api_nodes.util.conversions import audio_input_to_mp3, bytesio_to_image_tensor, tensor_to_bytesio

from . import fal, jobs, parallel, sockets
from .nodes_keys import FalKey
from .nodes_openrouter import reference_input

# web/fal_options.js fills model, variant and target_resolution from fal and shows only the widgets the model uses.
WIDGETS = {
    "upscale_factor": lambda: io.Float.Input("upscale_factor", default=2.0, min=1.0, max=200.0, step=0.5),
    "variant": lambda: io.Combo.Input("variant", options=["auto"]),
    "target_resolution": lambda: io.Combo.Input("target_resolution", options=["auto"]),
    "creativity": lambda: io.Float.Input("creativity", default=0.5, min=0.0, max=10.0, step=0.05, tooltip="How much detail the model may invent."),
    "prompt": lambda: io.String.Input("prompt", multiline=True, default=""),
    "negative_prompt": lambda: io.String.Input("negative_prompt", multiline=True, default=""),
    "strength": lambda: io.Float.Input("strength", default=0.85, min=0.0, max=1.0, step=0.01, tooltip="How much the masked area may change."),
    "seed": lambda: io.Int.Input("seed", default=0, min=0, max=2147483647, control_after_generate=True),
    "target_fps": lambda: io.Int.Input("target_fps", default=0, min=0, max=120, tooltip="0 = model default."),
    "frames_between": lambda: io.Int.Input("frames_between", default=1, min=1, max=8),
    "slowdown_factor": lambda: io.Int.Input("slowdown_factor", default=1, min=1, max=8, tooltip="2 = half speed."),
    "aspect_ratio": lambda: io.Combo.Input("aspect_ratio", options=["auto"]),
    "image_size": lambda: io.Combo.Input("image_size", options=["auto"]),
    "resolution": lambda: io.Combo.Input("resolution", options=["auto"]),
    "duration": lambda: io.Combo.Input("duration", options=["auto"]),
    "generate_audio": lambda: io.Boolean.Input("generate_audio", default=True),
    "batch": lambda: io.Int.Input("batch", default=1, min=1, max=10),
}


def model_payload(model, values):
    """Model parameters from the widget values the model uses."""
    payload = fal.required_defaults(model)
    for widget, param in fal.params(model).items():
        if widget not in values:
            continue
        value = values[widget]
        # "auto" is a real value only if the model offers it.
        if (value == "auto" and "auto" not in (param["enum"] or [])) or (widget == "target_fps" and value == 0):
            if param["required"]:
                raise ValueError(f"Model '{model}' needs a value for {widget}. Set {widget} to something other than auto.")
            continue
        # Empty text keeps the model default.
        if widget in ("prompt", "negative_prompt") and not value.strip():
            continue
        # Combo values are text, also for numbers.
        if param["type"] == "integer":
            value = round(float(value))
        elif param["type"] == "number":
            value = float(value)
        payload[param["name"]] = value
    return payload


def not_loaded(model, e):
    return (
        f"Could not load the settings of model '{model}' from fal ({type(e).__name__}). Check the internet connection. "
        "Without a loaded fal key, fal limits these requests: load a key, wait a minute, then run again."
    )


def check_values(model, values):
    try:
        params = fal.params(model)
    except requests.RequestException as e:
        return not_loaded(model, e)
    except (KeyError, IndexError, StopIteration):
        return f"Model '{model}' is no longer offered by fal. Pick another model in the model list."
    # Widgets the model does not use are hidden and not sent, whatever they hold.
    for widget, value in values.items():
        if widget in params and value != "auto" and value not in params[widget]["enum"]:
            return f"Model '{model}' does not support {widget} '{value}'. Set {widget} to one of: {', '.join(dict.fromkeys(['auto', *params[widget]['enum']]))}."
    return True


def check_inputs(model, task, widgets, connected, given=()):
    """Checks the connected image inputs against the model and that the node fills every required parameter.
    given: parameters the node always fills, like image_url."""
    try:
        uses = fal.uses(model, task)
    except requests.RequestException as e:
        return not_loaded(model, e)
    checked = sockets.check(model, uses, connected)
    if checked is not True:
        return checked
    _, required = fal.inputs(model)
    params = fal.params(model)
    provided = set(given) | {i["name"] for i in fal.image_inputs(model, task).values()} | {params[w]["name"] for w in widgets if w in params}
    if missing := required - provided:
        return f"Model '{model}' needs {', '.join(sorted(missing))}, which this node cannot provide. Pick another model."
    return True


def upload_inputs(api_key, model, task, files):
    """Uploads images, videos and audio to the model parameters they fill. files: {node input: [file, ...]}."""
    found = fal.image_inputs(model, task)
    payload = {}
    for name, items in files.items():
        param = found[name]
        if not param["list"] and len(items) > 1:
            raise ValueError(f"Model '{model}' takes only one file on {name}, but got {len(items)}. Connect a single one, not a batch.")
        upload = UPLOADS.get(name, upload_image)
        urls = [upload(api_key, item) for item in items]
        payload[param["name"]] = urls if param["list"] else urls[0]
    return payload


def first_url(result, kind):
    if kind in result:
        return result[kind]["url"]
    return result[kind + "s"][0]["url"]


def run_info(api_key, model, start, quantities):
    """Info text and the UI data that shows the run cost on the node. fal reports no cost per request,
    so it is the unit price times what the run produced."""
    try:
        cost = fal.cost(model, quantities)
    except requests.RequestException:
        # The result is paid for already, a missing price must not throw it away.
        cost = ""
    parts =[f"Alias: {api_key}", f"Model: {model}", f"Time: {time.time() - start:.1f} s"]
    if cost:
        parts.append(f"Cost: {cost}")
    return " · ".join(parts), {"maybaum_cost": [cost]}


def image_quantities(images):
    return {"image": images.shape[0], "megapixel": images.shape[0] * images.shape[1] * images.shape[2] / 1e6}


def video_describe(api_key, model, start):
    """describe(video) -> (info, cost) for a fal video result. The cost depends on its length."""

    def describe(video):
        info, ui = run_info(api_key, model, start, {"video": 1, "second": float(video.get_duration())})
        return info, ui["maybaum_cost"][0]

    return describe


def finish_video(api_key, model, job, start):
    """Waits for a submitted fal video job and downloads it. Returns the file content and describe(video)."""
    result = fal.wait(api_key, model, job)
    return fal.download(first_url(result, "video")), video_describe(api_key, model, start)


def resume_video(job):
    """Continues a background job after a restart, from the request fal gave."""
    return finish_video(job["alias"], job["model"], job["handle"], time.time())


jobs.resumers["fal"] = resume_video


def upload_video(api_key, video):
    buffer = BytesIO()
    # Keeps the original streams if they fit into MP4, otherwise transcodes.
    video.save_to(buffer, format=Types.VideoContainer.MP4)
    return fal.upload(api_key, buffer.getvalue(), "video/mp4", "input.mp4")


def video_work(api_key, video, model, **values):
    """Upscale and interpolate: one video in, one video out."""
    start = time.time()
    payload = {"video_url": upload_video(api_key, video), **model_payload(model, values)}
    return finish_video(api_key, model, fal.submit(api_key, model, payload), start)


def video_schema(node_id, display_name, description, widgets):
    return io.Schema(
        node_id=node_id,
        display_name=display_name,
        category="Maybaum",
        description=description,
        inputs=[
            FalKey.Input("api_key", display_name="API Key"),
            io.Video.Input("video"),
            io.Combo.Input("model", options=[]),
            *(WIDGETS[w]() for w in widgets),
        ],
        outputs=[io.Video.Output(), io.String.Output(display_name="info")],
    )


def resize_to(image, height, width):
    if image.shape[1:3] == (height, width):
        return image
    return comfy.utils.common_upscale(image.movedim(-1, 1), width, height, "bilinear", "disabled").movedim(1, -1)


def upload_image(api_key, image):
    return fal.upload(api_key, tensor_to_bytesio(image, total_pixels=None).getvalue(), "image/png", "input.png")


def upload_audio(api_key, audio):
    return fal.upload(api_key, audio_input_to_mp3(audio).getvalue(), "audio/mpeg", "input.mp3")


def split_audio(audio):
    """An AUDIO batch as single clips, the converter takes one at a time."""
    waveform = audio["waveform"]
    return [{"waveform": waveform[i : i + 1], "sample_rate": audio["sample_rate"]} for i in range(waveform.shape[0])]


# Node input -> upload function. Everything else is an image.
UPLOADS = {"reference_videos": upload_video, "reference_audio": upload_audio}


class MaybaumFalImageUpscale(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MaybaumFalImageUpscale",
            display_name="fal Image Upscale",
            category="Maybaum",
            description="Upscales images via fal.",
            inputs=[
                FalKey.Input("api_key", display_name="API Key"),
                io.Image.Input("image"),
                io.Combo.Input("model", options=[]),
                *(WIDGETS[w]() for w in ("upscale_factor", "variant", "target_resolution", "creativity", "prompt")),
            ],
            outputs=[io.Image.Output(), io.String.Output(display_name="info"), io.Mask.Output(display_name="mask")],
        )

    @classmethod
    def validate_inputs(cls, model, variant, target_resolution):
        return check_values(model, {"variant": variant, "target_resolution": target_resolution})

    @classmethod
    @parallel.node
    def execute(cls, api_key, image, model, **values):
        start = time.time()
        params = model_payload(model, values)
        images, masks = [], []
        for single in image:
            result = fal.run(api_key, model, {"image_url": upload_image(api_key, single), **params})
            upscaled = bytesio_to_image_tensor(BytesIO(fal.download(first_url(result, "image"))))
            # Mask as in LoadImage: 1 = transparent. Empty without alpha channel.
            masks.append(1.0 - upscaled[..., 3] if upscaled.shape[-1] == 4 else torch.zeros(upscaled.shape[:3]))
            images.append(upscaled[..., :3])
        images = torch.cat(images)
        info, ui = run_info(api_key, model, start, image_quantities(images))
        return io.NodeOutput(images, info, torch.cat(masks), ui=ui)


INPAINT_WIDGETS = ("prompt", "negative_prompt", "strength", "seed")


class MaybaumFalImageInpaint(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MaybaumFalImageInpaint",
            display_name="fal Image Inpaint",
            category="Maybaum",
            description="Repaints the masked area via fal.",
            inputs=[
                FalKey.Input("api_key", display_name="API Key"),
                io.Image.Input("image"),
                io.Mask.Input("mask", tooltip="White = repaint."),
                io.Combo.Input("model", options=[]),
                *(WIDGETS[w]() for w in INPAINT_WIDGETS),
                io.Boolean.Input("keep_unmasked", default=True, tooltip="Leaves everything outside the mask unchanged."),
                io.Image.Input("reference_image", optional=True),
            ],
            outputs=[io.Image.Output(), io.String.Output(display_name="info")],
        )

    @classmethod
    def validate_inputs(cls, model, input_types=None):
        checked = check_values(model, {})
        if checked is not True:
            return checked
        names, _ = fal.inputs(model)
        if not names & {"mask_url", "mask_image_url"}:
            return f"Model '{model}' cannot repaint a masked area. Pick an inpainting model."
        return check_inputs(model, "image_inpaint", INPAINT_WIDGETS, sockets.linked(input_types), given=("image_url", "mask_url", "mask_image_url"))

    @classmethod
    @parallel.node
    def execute(cls, api_key, image, mask, model, keep_unmasked, reference_image=None, **values):
        start = time.time()
        names, _ = fal.inputs(model)
        mask_name = next(n for n in ("mask_url", "mask_image_url") if n in names)
        params = model_payload(model, values)
        if reference_image is not None:
            params.update(upload_inputs(api_key, model, "image_inpaint", {"reference_image": [reference_image[0]]}))
        height, width = image.shape[1:3]
        mask = resize_to(mask.unsqueeze(-1), height, width)
        images = []
        for i, single in enumerate(image):
            single_mask = mask[min(i, len(mask) - 1)]
            payload = {"image_url": upload_image(api_key, single), mask_name: upload_image(api_key, single_mask.expand(-1, -1, 3)), **params}
            result = fal.run(api_key, model, payload)
            # Some models return another size. Back to the input size, so the mask fits and the batch stays one size.
            painted = resize_to(bytesio_to_image_tensor(BytesIO(fal.download(first_url(result, "image"))), mode="RGB"), height, width)[0]
            images.append(torch.lerp(single, painted, single_mask) if keep_unmasked else painted)
        images = torch.stack(images)
        info, ui = run_info(api_key, model, start, image_quantities(images))
        return io.NodeOutput(images, info, ui=ui)


class MaybaumFalVideoUpscale(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return video_schema(
            "MaybaumFalVideoUpscale", "fal Video Upscale",
            "Upscales videos via fal.",
            ("upscale_factor", "variant", "target_resolution", "creativity", "prompt", "target_fps"),
        )

    @classmethod
    def validate_inputs(cls, model, variant, target_resolution):
        return check_values(model, {"variant": variant, "target_resolution": target_resolution})

    work = staticmethod(video_work)

    @classmethod
    @parallel.node
    def execute(cls, **inputs):
        return jobs.video_result(*cls.work(**inputs))


class MaybaumFalVideoInterpolate(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return video_schema(
            "MaybaumFalVideoInterpolate", "fal Video Interpolate",
            "Raises the frame rate or creates slow motion via fal.",
            ("variant", "target_fps", "frames_between", "slowdown_factor"),
        )

    @classmethod
    def validate_inputs(cls, model, variant):
        return check_values(model, {"variant": variant})

    work = staticmethod(video_work)

    @classmethod
    @parallel.node
    def execute(cls, **inputs):
        return jobs.video_result(*cls.work(**inputs))


IMAGE_WIDGETS = ("prompt", "negative_prompt", "aspect_ratio", "image_size", "resolution", "batch", "seed")


class MaybaumFalImage(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MaybaumFalImage",
            display_name="fal Image",
            category="Maybaum",
            description="Generates and edits images via fal.",
            inputs=[
                FalKey.Input("api_key", display_name="API Key"),
                io.Combo.Input("model", options=[]),
                *(WIDGETS[w]() for w in IMAGE_WIDGETS),
                reference_input(),
            ],
            outputs=[io.Image.Output(), io.String.Output(display_name="info"), io.Mask.Output(display_name="mask")],
        )

    @classmethod
    def validate_inputs(cls, model, aspect_ratio, image_size, resolution, input_types=None):
        checked = check_values(model, {"aspect_ratio": aspect_ratio, "image_size": image_size, "resolution": resolution})
        if checked is not True:
            return checked
        return check_inputs(model, "image", IMAGE_WIDGETS, sockets.linked(input_types))

    @classmethod
    @parallel.node
    def execute(cls, api_key, model, reference_images=None, **values):
        start = time.time()
        payload = model_payload(model, values)
        if reference_images:
            payload.update(upload_inputs(api_key, model, "image", {"reference_images": [image for batch in reference_images.values() for image in batch]}))
        result = fal.run(api_key, model, payload)
        images, masks = [], []
        for item in result.get("images") or [result["image"]]:
            image = bytesio_to_image_tensor(BytesIO(fal.download(item["url"])))
            # Mask as in LoadImage: 1 = transparent. Empty without alpha channel.
            masks.append(1.0 - image[..., 3] if image.shape[-1] == 4 else torch.zeros(image.shape[:3]))
            images.append(image[..., :3])
        images = torch.cat(images)
        info, ui = run_info(api_key, model, start, image_quantities(images))
        return io.NodeOutput(images, info, torch.cat(masks), ui=ui)


VIDEO_WIDGETS = ("prompt", "negative_prompt", "duration", "aspect_ratio", "resolution", "generate_audio", "seed")


class MaybaumFalVideo(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="MaybaumFalVideo",
            display_name="fal Video",
            category="Maybaum",
            description="Generates videos from text, images, reference videos or audio via fal.",
            inputs=[
                FalKey.Input("api_key", display_name="API Key"),
                io.Combo.Input("model", options=[]),
                *(WIDGETS[w]() for w in VIDEO_WIDGETS),
                io.Image.Input("first_frame", optional=True),
                io.Image.Input("last_frame", optional=True),
                reference_input(),
                io.Autogrow.Input(
                    "reference_videos",
                    template=io.Autogrow.TemplatePrefix(io.Video.Input("video"), prefix="video_", min=0, max=10),
                    tooltip="In the prompt as @Video1, @Video2, ... for models like Seedance.",
                ),
                io.Autogrow.Input(
                    "reference_audio",
                    template=io.Autogrow.TemplatePrefix(io.Audio.Input("audio"), prefix="audio_", min=0, max=10),
                    tooltip="In the prompt as @Audio1, @Audio2, ... Accepts batches.",
                ),
            ],
            outputs=[io.Video.Output(), io.String.Output(display_name="info")],
        )

    @classmethod
    def validate_inputs(cls, model, duration, aspect_ratio, resolution, input_types=None):
        checked = check_values(model, {"duration": duration, "aspect_ratio": aspect_ratio, "resolution": resolution})
        if checked is not True:
            return checked
        return check_inputs(model, "video", VIDEO_WIDGETS, sockets.linked(input_types))

    @staticmethod
    def work(api_key, model, first_frame=None, last_frame=None, reference_images=None, reference_videos=None, reference_audio=None, **values):
        """Generates the video. Returns the file content and describe(video) -> (info, cost)."""
        start = time.time()
        payload = model_payload(model, values)
        files = {name: [image[0]] for name, image in (("first_frame", first_frame), ("last_frame", last_frame)) if image is not None}
        if reference_images:
            files["reference_images"] = [image for batch in reference_images.values() for image in batch]
        if reference_videos:
            files["reference_videos"] = [video for video in reference_videos.values() if video is not None]
        if reference_audio:
            files["reference_audio"] = [clip for audio in reference_audio.values() if audio is not None for clip in split_audio(audio)]
        payload.update(upload_inputs(api_key, model, "video", {name: items for name, items in files.items() if items}))
        return finish_video(api_key, model, fal.submit(api_key, model, payload), start)

    @classmethod
    @parallel.node
    def execute(cls, **inputs):
        return jobs.video_result(*cls.work(**inputs))
