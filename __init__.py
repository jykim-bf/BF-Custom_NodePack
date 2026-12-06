from typing_extensions import override

from comfy_api.latest import ComfyExtension, io

from .load_image import LoadImage
from .preview_save import PreviewSave
from .resolution_picker import ResolutionPicker
from .seed import Seed

WEB_DIRECTORY = "./web"


class BFExtension(ComfyExtension):
    @override
    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        return [ResolutionPicker, Seed, LoadImage, PreviewSave]


async def comfy_entrypoint() -> BFExtension:
    return BFExtension()


__all__ = ["WEB_DIRECTORY", "comfy_entrypoint"]
