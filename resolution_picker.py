from comfy_api.latest import io
from nodes import MAX_RESOLUTION


class ResolutionPicker(io.ComfyNode):
    """Output the picked width and height. The aspect ratio, megapixel and multiple pickers live in the frontend."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="BF_ResolutionPicker",
            display_name="BF Resolution Picker",
            category="BF/utils",
            description="Pick a width and height from the sizes that fit an aspect ratio, a megapixel target and a multiple.",
            inputs=[
                io.Int.Input("width", default=1024, min=8, max=MAX_RESOLUTION, step=8),
                io.Int.Input("height", default=1024, min=8, max=MAX_RESOLUTION, step=8),
            ],
            outputs=[
                io.Int.Output("width"),
                io.Int.Output("height"),
            ],
        )

    @classmethod
    def execute(cls, width: int, height: int) -> io.NodeOutput:
        return io.NodeOutput(width, height)
