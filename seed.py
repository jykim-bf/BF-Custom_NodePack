from comfy_api.latest import io
from comfy_extras.nodes_custom_sampler import Noise_RandomNoise


class Seed(io.ComfyNode):
    """One seed as INT and NOISE. -1 (random) is replaced with a real seed by the frontend when queueing."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="BF_Seed",
            display_name="BF Seed",
            category="BF/utils",
            description="One seed as both a SEED (INT) and a NOISE output. -1 picks a new random seed on every queue; the last 5 queued seeds stay as buttons.",
            inputs=[
                # the frontend adds a randomize-after-queue control to inputs named "seed" unless told not to
                io.Int.Input("seed", default=-1, min=-1, max=0xffffffffffffffff, control_after_generate=False),
            ],
            outputs=[
                io.Int.Output("SEED"),
                io.Noise.Output("NOISE"),
            ],
        )

    @classmethod
    def execute(cls, seed: int) -> io.NodeOutput:
        if seed == -1:
            raise ValueError("BF Seed got -1 (random). The ComfyUI frontend replaces it with a real seed when queueing; pass a real seed when queueing through the API.")
        return io.NodeOutput(seed, Noise_RandomNoise(seed))
