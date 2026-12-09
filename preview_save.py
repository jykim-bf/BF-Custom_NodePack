import os
import shutil
from fractions import Fraction

from aiohttp import web
from PIL import Image

import folder_paths
from comfy.cli_args import args
from comfy_api.latest import InputImpl, Types, io, ui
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


class PreviewSaveVideo(io.ComfyNode):
    """Preview a video as Save Video would write it; the frontend's Approve Save button copies it to the output folder."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="BF_PreviewSaveVideo",
            display_name="BF Preview Save Video",
            category="BF/video",
            description="Previews a video without saving it. Approve Save copies the previewed MP4, metadata included, to the output folder. Takes a video, or images with fps like Create Video; audio replaces the video's sound.",
            inputs=[
                io.Video.Input("video", optional=True),
                io.Image.Input("images", optional=True, tooltip="Frames to make the video from, used instead of video."),
                io.Audio.Input("audio", optional=True, tooltip="Sound for the images, or to replace the video's sound."),
                io.String.Input("filename_prefix", default="video/ComfyUI", tooltip="Used when you approve. May include a subfolder (folder/name) and tokens such as %date:yyyy-MM-dd%."),
                io.Float.Input("fps", default=30.0, min=1.0, max=120.0, step=1.0, tooltip="Frame rate for images."),
            ],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
        )

    @classmethod
    def execute(cls, fps: float, filename_prefix: str, video=None, images=None, audio=None) -> io.NodeOutput:
        if images is not None:
            video = InputImpl.VideoFromComponents(Types.VideoComponents(images=images, audio=audio, frame_rate=Fraction(fps)))
        elif video is None:
            raise ValueError("Connect a video or images.")
        elif audio is not None:
            frames = video.get_components()
            video = InputImpl.VideoFromComponents(Types.VideoComponents(images=frames.images, audio=audio, frame_rate=frames.frame_rate))
        width, height = video.get_dimensions()
        full_output_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path("ComfyUI_temp_video", folder_paths.get_temp_directory(), width, height)
        metadata = None
        if not args.disable_metadata:
            metadata = dict(cls.hidden.extra_pnginfo or {})
            if cls.hidden.prompt is not None:
                metadata["prompt"] = cls.hidden.prompt
        file = f"{filename}_{counter:05}_.mp4"
        # the same encoding as Save Video's default (auto format, auto codec)
        video.save_to(os.path.join(full_output_folder, file), format=Types.VideoContainer.MP4, codec=Types.VideoCodec.AUTO, metadata=metadata or None)
        preview = ui.PreviewVideo([ui.SavedResult(file, subfolder, io.FolderType.temp)]).as_dict()
        preview["filename_prefix"] = [filename_prefix]
        return io.NodeOutput(ui=preview)


class PreviewSaveAudio(io.ComfyNode):
    """Preview audio like Preview Audio; the frontend's Approve Save button copies it to the output folder."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="BF_PreviewSaveAudio",
            display_name="BF Preview Save Audio",
            category="BF/audio",
            description="Previews audio without saving it. Approve Save copies the previewed FLAC, metadata included, to the output folder.",
            inputs=[
                io.Audio.Input("audio"),
                io.String.Input("filename_prefix", default="audio/ComfyUI", tooltip="Used when you approve. May include a subfolder (folder/name) and tokens such as %date:yyyy-MM-dd%."),
            ],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
        )

    @classmethod
    def execute(cls, audio, filename_prefix: str) -> io.NodeOutput:
        preview = ui.PreviewAudio(audio, cls=cls).as_dict()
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

    # the previews are PNG, MP4 or FLAC; width and height only fill %width%/%height% in the prefix
    extension = os.path.splitext(sources[0])[1]
    if extension == ".png":
        with Image.open(sources[0]) as first:
            width, height = first.size
    elif extension == ".mp4":
        width, height = InputImpl.VideoFromFile(sources[0]).get_dimensions()
    else:
        width, height = 0, 0
    try:
        full_output_folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(body["filename_prefix"], folder_paths.get_output_directory(), width, height)
    except Exception:
        return web.json_response({"error": "filename_prefix must stay inside the output folder."}, status=400)

    saved = []
    for batch_number, source in enumerate(sources):
        # Save Audio names files without the trailing underscore
        file = f"{filename.replace('%batch_num%', str(batch_number))}_{counter:05}{'' if extension == '.flac' else '_'}{extension}"
        shutil.copyfile(source, os.path.join(full_output_folder, file))
        saved.append({"filename": file, "subfolder": subfolder, "type": "output"})
        counter += 1
    return web.json_response({"images": saved})
