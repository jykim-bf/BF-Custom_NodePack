import asyncio
import os
import sys

import numpy as np
import torch
from aiohttp import web
from PIL import Image, ImageOps, ImageSequence

import comfy.model_management
import node_helpers
from comfy_api.latest import io
from server import PromptServer

EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff")


def clean_path(path):
    # Windows "Copy as path" wraps the path in quotes
    return path.strip().strip('"')


class LoadImage(io.ComfyNode):
    """Load Image that reads the file where it is; the frontend's Choose Image button fills in the path."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="BF_LoadImage",
            display_name="BF Load Image",
            category="BF/image",
            description="Loads an image from any folder or network drive without copying it to the input folder.",
            inputs=[
                io.String.Input("image", default="", tooltip="Full path of the image file. Choose Image fills it in."),
            ],
            outputs=[
                io.Image.Output(),
                io.Mask.Output(),
            ],
        )

    @classmethod
    def fingerprint_inputs(cls, image):
        stat = os.stat(clean_path(image))
        return stat.st_mtime_ns, stat.st_size

    @classmethod
    def execute(cls, image) -> io.NodeOutput:
        dtype = comfy.model_management.intermediate_dtype()
        device = comfy.model_management.intermediate_device()
        img = node_helpers.pillow(Image.open, clean_path(image))

        images = []
        masks = []
        for frame in ImageSequence.Iterator(img):
            frame = node_helpers.pillow(ImageOps.exif_transpose, frame)
            rgb = frame.convert("RGB")
            if images and rgb.size != size:
                continue
            size = rgb.size
            images.append(torch.from_numpy(np.array(rgb).astype(np.float32) / 255.0))
            if "A" in frame.getbands():
                masks.append(1.0 - torch.from_numpy(np.array(frame.getchannel("A")).astype(np.float32) / 255.0))
            else:
                masks.append(torch.zeros((64, 64), dtype=torch.float32))

        return io.NodeOutput(torch.stack(images).to(device=device, dtype=dtype), torch.stack(masks).to(device=device, dtype=dtype))


DIALOG = """
import os, sys, tkinter
from tkinter import filedialog
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
path = filedialog.askopenfilename(parent=root, title="Choose Image", initialdir=sys.argv[1] or None, filetypes=[("Images", sys.argv[2])])
sys.stdout.buffer.write(os.path.normpath(path).encode() if path else b"")
"""


# The dialog opens on the machine running ComfyUI, which is what gives a real path the browser can't.
# It runs in its own process: Tk needs the main thread on macOS, and a server without tkinter
# or a display (Docker, cloud GPUs) then only loses the dialog, not the node.
@PromptServer.instance.routes.post("/bf/choose_image")
async def choose_image(request):
    body = await request.json()
    # Tk matches patterns case-sensitively on Linux
    patterns = " ".join(f"*{e} *{e.upper()}" for e in EXTENSIONS)
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", DIALOG, os.path.dirname(clean_path(body["image"])), patterns,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    path, _ = await process.communicate()
    if process.returncode != 0:
        return web.json_response({"error": "This ComfyUI can't open a file dialog (it needs tkinter and a desktop). Paste the image path instead."}, status=500)
    return web.json_response({"image": path.decode()})


# Only image files are served, so the preview route can't be used to read other files.
@PromptServer.instance.routes.get("/bf/view_image")
async def view_image(request):
    path = clean_path(request.query.get("image", ""))
    if not path.lower().endswith(EXTENSIONS) or not os.path.isfile(path):
        return web.Response(status=404)
    return web.FileResponse(path)
