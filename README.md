# BF Custom Node Pack

Dependency-free workflow utility nodes for ComfyUI. All nodes are in the `BF` category of the node library.

## BF Multi SetGet

![BF Multi SetGet](docs/images/multi_setget.png)

Set and get many values from a single node, without wires across the graph.

- The node starts with one empty row (`input1` / `output1`). Using a row adds a new empty row below it.
- **Set:** connect something to a row's input. The row is named after its type (`model1`, `clip1`, `vae1`, ...); edit the `set N` widget to rename it. The row's output passes the value through.
- **Get:** connect a row's output first. It picks the first Set whose type fits the target; change it with the `get N` widget.
- One node can mix Set and Get rows. Disconnecting a row removes it.
- Gets see Sets in the same graph and in parent graphs, so a Get inside a subgraph can read a Set from the root graph.
- The node is frontend-only. When a prompt is queued, each Get is replaced by a direct link to the original source, so it adds no execution cost. Bypassing or muting the node does not drop its values.

An example workflow is in `example_workflows/multi_setget.json`, also available in ComfyUI's template browser.

## BF Resolution Picker

![BF Resolution Picker](docs/images/resolution_picker.png)

Shows the sizes that fit an aspect ratio, a megapixel target and a multiple, so you can pick one instead of keeping a table in a note.

- Set `aspect_ratio`, `megapixels` and `multiple`; the `resolution` list shows the matching sizes with their megapixels and how far they are from the ratio. For 3:4, 1 MP, multiple 32:
  `864 × 1152 (0.95 MP, exact 3:4)`, `896 × 1184 (1.01 MP, +0.9%)`, `960 × 1280 (1.17 MP, exact 3:4)`, ...
- Changing the conditions picks the plainly rounded size, the same one the core Resolution Selector returns.
- The picked size is the node's `width` and `height` output. Sizes come only from the list; there are no width/height fields to type into.
- 1 MP is 1024 × 1024, as in the core Resolution Selector.

## BF Seed

![BF Seed](docs/images/seed.png)

One seed as both a `SEED` (INT) and a `NOISE` output, so KSampler and SamplerCustomAdvanced can share it.

- `NOISE` is the same noise the core RandomNoise node makes for that seed.
- `-1` (**🎲 Randomize Each Time**) picks a new random seed on every queue, one per batch. The seed actually used goes into the prompt and the workflow saved with the image, so the image can be reproduced.
- **🎲 New Fixed Random** sets a new random seed that stays fixed.
- The last 5 queued seeds are shown as **♻️** buttons, newest first; click one to fix the seed to it. The list is saved with the workflow.
- When queueing through the API, pass a real seed: `-1` is replaced only by the ComfyUI frontend.

## BF Load Image

![BF Load Image](docs/images/load_image.png)

Loads an image from wherever it is: any folder, another drive or a network share. Unlike Load Image, nothing is copied to the input folder.

- **📂 Choose Image** opens a file dialog and puts the file's full path in `image`. You can also paste a path; quotes from Windows "Copy as path" are fine.
- The image is previewed on the node and output as `IMAGE` and `MASK`, like Load Image.
- The workflow stores only the path. Changing the file is picked up on the next queue.
- The file dialog opens on the computer running ComfyUI and needs tkinter and a desktop there. On a remote or headless server (Docker, cloud GPUs), type the path as the server sees it.

## BF Preview Save

![BF Preview Save](docs/images/preview_save.png)

Preview first, save only what you approve.

- Runs like Preview Image: the images are shown but nothing is written to the output folder.
- **✅ Approve Save** copies the previewed images to the output folder, named like Save Image (`ComfyUI_00012_.png`). A batch is saved as a whole. The files are the previews themselves, so pixels and workflow metadata are kept.
- `filename_prefix` works as in Save Image, including a subfolder (`approved/ComfyUI`) and tokens such as `%date:yyyy-MM-dd%`. The value from the run is used.
- After saving, the button is disabled until the next preview. ComfyUI clears its temp folder on start, so previews from before a restart can no longer be saved and the button turns off.

## Install

Clone into `ComfyUI/custom_nodes` and restart ComfyUI:

```
cd ComfyUI/custom_nodes
git clone https://github.com/jykim-bf/BF-Custom_NodePack
```

## License

MIT
