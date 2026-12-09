from typing_extensions import override

from comfy_api.latest import ComfyExtension, io

from .load_media import LoadAudio, LoadImage, LoadVideo
from .preview_save import PreviewSave, PreviewSaveAudio, PreviewSaveVideo
from .resolution_picker import ResolutionPicker
from .seed import Seed

WEB_DIRECTORY = "./web"


class BFExtension(ComfyExtension):
    @override
    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        return [ResolutionPicker, Seed, LoadImage, LoadVideo, LoadAudio, PreviewSave, PreviewSaveVideo, PreviewSaveAudio]


async def comfy_entrypoint() -> BFExtension:
    return BFExtension()


__all__ = ["WEB_DIRECTORY", "comfy_entrypoint"]
