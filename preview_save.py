import os
import shutil

from aiohttp import web
from PIL import Image

import folder_paths
from comfy_api.latest import io, ui
from server import PromptServer


class PreviewSave(io.ComfyNode):
    """Preview like Preview Image; the frontend's Approve Save button copies the previews to the output folder."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="BF_PreviewSave",
            display_name="BF Preview Save",
            category="BF/image",
            description="Previews images without saving them. Approve Save copies the previewed images, metadata included, to the output folder.",
            inputs=[
                io.Image.Input("images"),
                io.String.Input("filename_prefix", default="ComfyUI", tooltip="Used when you approve. May include a subfolder (folder/name) and tokens such as %date:yyyy-MM-dd%."),
            ],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
        )

    @classmethod
    def execute(cls, images, filename_prefix: str) -> io.NodeOutput:
        preview = ui.PreviewImage(images, cls=cls).as_dict()
        preview["filename_prefix"] = [filename_prefix]
        return io.NodeOutput(ui=preview)


# Copies previews from the temp folder, so the saved files are byte-identical to what was shown.
# Both ends are checked here: sources must stay inside temp, get_save_image_path keeps the target inside output.
@PromptServer.instance.routes.post("/bf/approve_save")
async def approve_save(request):
    body = await request.json()
    temp_dir = os.path.abspath(folder_paths.get_temp_directory())
    sources = []
    for image in body["images"]:
        path = os.path.abspath(os.path.join(temp_dir, image.get("subfolder", ""), image["filename"]))
        if not folder_paths.is_within_directory(temp_dir, path):
            return web.json_response({"error": "Preview files must be in the temp folder."}, status=400)
        if not os.path.isfile(path):
            return web.json_response({"error": "The preview files are gone. ComfyUI clears the temp folder when it starts."}, status=404)
        sources.append(path)

    with Image.open(sources[0]) as first:
        width, height = first.size
    try:
        full_output_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(body["filename_prefix"], folder_paths.get_output_directory(), width, height)
    except Exception:
        return web.json_response({"error": "filename_prefix must stay inside the output folder."}, status=400)

    saved = []
    for batch_number, source in enumerate(sources):
        file = f"{filename.replace('%batch_num%', str(batch_number))}_{counter:05}_.png"
        shutil.copyfile(source, os.path.join(full_output_folder, file))
        saved.append({"filename": file, "subfolder": subfolder, "type": "output"})
        counter += 1
    return web.json_response({"images": saved})
