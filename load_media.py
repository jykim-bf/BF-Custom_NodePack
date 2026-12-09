import asyncio
import base64
import os
import shutil
import subprocess
import sys
import traceback

import numpy as np
import torch
from aiohttp import web
from PIL import Image, ImageOps, ImageSequence

import comfy.model_management
import node_helpers
from comfy_api.latest import InputImpl, io
from comfy_extras.nodes_audio import load as load_audio
from server import PromptServer

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff")
VIDEO_EXTENSIONS = (".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v")
AUDIO_EXTENSIONS = (".wav", ".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac")
# dialog title and file filter per kind; audio can also come from a video's audio track, as in Load Audio
KINDS = {
    "image": ("Choose Image", "Images", IMAGE_EXTENSIONS),
    "video": ("Choose Video", "Videos", VIDEO_EXTENSIONS),
    "audio": ("Choose Audio", "Audio", AUDIO_EXTENSIONS + VIDEO_EXTENSIONS),
}


def is_wsl() -> bool:
    return "microsoft" in os.uname().release.lower() if hasattr(os, "uname") else False


def get_powershell_path() -> str | None:
    p = shutil.which("powershell.exe")
    if p:
        return p
    for candidate in (
        "/mnt/c/WINDOWS/System32/WindowsPowerShell/v1.0/powershell.exe",
        "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
    ):
        if os.path.isfile(candidate):
            return candidate
    return None


def get_wslpath_path() -> str | None:
    p = shutil.which("wslpath")
    if p:
        return p
    return "/usr/bin/wslpath" if os.path.isfile("/usr/bin/wslpath") else None


def clean_path(path: str) -> str:
    p = path.strip().strip('"')
    wslpath_exe = get_wslpath_path()
    if is_wsl() and len(p) >= 3 and p[1:3] in (":\\", ":/") and wslpath_exe:
        res = subprocess.run([wslpath_exe, "-u", p], capture_output=True, text=True)
        if res.returncode == 0:
            return res.stdout.strip()
    return p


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
        return file_fingerprint(image)

    @classmethod
    def execute(cls, image) -> io.NodeOutput:
        dtype = comfy.model_management.intermediate_dtype()
        device = comfy.model_management.intermediate_device()
        img = node_helpers.pillow(Image.open, clean_path(image))

        images = []
        masks = []
        size = None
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

        return io.NodeOutput(
            torch.stack(images).to(device=device, dtype=dtype),
            torch.stack(masks).to(device=device, dtype=dtype),
        )


def file_fingerprint(path):
    stat = os.stat(clean_path(path))
    return stat.st_mtime_ns, stat.st_size


class LoadVideo(io.ComfyNode):
    """Load Video that reads the file where it is; the frontend's Choose Video button fills in the path."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="BF_LoadVideo",
            display_name="BF Load Video",
            category="BF/video",
            description="Loads a video from any folder or network drive without copying it to the input folder. Also outputs its frames, audio and frame rate, like Get Video Components.",
            inputs=[
                io.String.Input("video", default="", tooltip="Full path of the video file. Choose Video fills it in."),
                io.Boolean.Input("decode_frames", default=False, tooltip="Decode the frames for the images output. The frontend sets this when images is connected, since frames take a lot of memory."),
            ],
            outputs=[
                io.Video.Output(),
                io.Image.Output(display_name="images"),
                io.Audio.Output(display_name="audio"),
                io.Float.Output(display_name="fps"),
            ],
        )

    @classmethod
    def fingerprint_inputs(cls, video, decode_frames):
        return file_fingerprint(video)

    @classmethod
    def execute(cls, video, decode_frames) -> io.NodeOutput:
        path = clean_path(video)
        source = InputImpl.VideoFromFile(path)
        images = source.get_components().images if decode_frames else None
        try:
            waveform, sample_rate = load_audio(path)
            audio = {"waveform": waveform.unsqueeze(0), "sample_rate": sample_rate}
        except ValueError:  # no audio track
            audio = None
        return io.NodeOutput(source, images, audio, float(source.get_frame_rate()))


class LoadAudio(io.ComfyNode):
    """Load Audio that reads the file where it is; the frontend's Choose Audio button fills in the path."""

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="BF_LoadAudio",
            display_name="BF Load Audio",
            category="BF/audio",
            description="Loads audio, or the audio track of a video, from any folder or network drive without copying it to the input folder.",
            inputs=[
                io.String.Input("audio", default="", tooltip="Full path of the audio or video file. Choose Audio fills it in."),
            ],
            outputs=[
                io.Audio.Output(),
            ],
        )

    @classmethod
    def fingerprint_inputs(cls, audio):
        return file_fingerprint(audio)

    @classmethod
    def execute(cls, audio) -> io.NodeOutput:
        waveform, sample_rate = load_audio(clean_path(audio))
        return io.NodeOutput({"waveform": waveform.unsqueeze(0), "sample_rate": sample_rate})


WIN_DIALOG_PS_TEMPLATE = """
Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.Application]::EnableVisualStyles()

$owner = New-Object System.Windows.Forms.Form -Property @{{
    TopMost = $true
    ShowInTaskbar = $false
    WindowState = 'Minimized'
}}
$owner.Show()
$owner.Activate()

$wshell = New-Object -ComObject WScript.Shell
$null = $wshell.AppActivate($PID)

$dlg = New-Object System.Windows.Forms.OpenFileDialog
$dlg.AutoUpgradeEnabled = $true
$dlg.Title = {title_literal}
$dlg.Filter = {filter_literal}
$initDir = {init_dir_literal}
if ($initDir -and (Test-Path -LiteralPath $initDir)) {{ $dlg.InitialDirectory = $initDir }}

if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) {{
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    Write-Output $dlg.FileName
}}
$owner.Dispose()
"""

TK_DIALOG = """
import os, sys, tkinter
from tkinter import filedialog
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
init_dir = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] and os.path.isdir(sys.argv[1]) else None
path = filedialog.askopenfilename(parent=root, title=sys.argv[3], initialdir=init_dir, filetypes=[(sys.argv[4], sys.argv[2])])
sys.stdout.buffer.write(os.path.normpath(path).encode() if path else b"")
"""


@PromptServer.instance.routes.post("/bf/choose_file")
async def choose_file(request):
    try:
        body = await request.json()
        title, label, extensions = KINDS[body["kind"]]
        raw_path = clean_path(body.get("path", ""))
        current_dir = os.path.dirname(raw_path) if raw_path else ""

        ps_exe = get_powershell_path()
        wslpath_exe = get_wslpath_path()

        # 1) WSL 환경: Windows 네이티브 탐색기 최상단 호출
        if is_wsl() and ps_exe and wslpath_exe:
            win_init_dir = ""
            if current_dir and os.path.exists(current_dir):
                proc_w = await asyncio.create_subprocess_exec(
                    wslpath_exe, "-w", current_dir,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                )
                w_out, _ = await proc_w.communicate()
                if proc_w.returncode == 0:
                    win_init_dir = w_out.decode("utf-8", errors="ignore").strip()

            ps_literal = "'" + win_init_dir.replace("'", "''") + "'"
            ps_filter = f"{label}|" + ";".join("*" + e for e in extensions) + "|All Files|*.*"
            ps_script = WIN_DIALOG_PS_TEMPLATE.format(init_dir_literal=ps_literal, title_literal=f"'{title}'", filter_literal=f"'{ps_filter}'")
            encoded_cmd = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")

            process = await asyncio.create_subprocess_exec(
                ps_exe, "-NoProfile", "-STA", "-EncodedCommand", encoded_cmd,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            win_path_bytes, err_bytes = await process.communicate()
            if process.returncode != 0:
                err_msg = err_bytes.decode("utf-8", errors="ignore").strip()
                print(f"[BF Load] PowerShell dialog error: {err_msg}")
                return web.json_response({"error": f"Windows dialog failed: {err_msg}"}, status=500)

            win_path = win_path_bytes.decode("utf-8", errors="ignore").strip()
            if not win_path:
                return web.json_response({"path": ""})

            proc_u = await asyncio.create_subprocess_exec(
                wslpath_exe, "-u", win_path,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            wsl_path_bytes, _ = await proc_u.communicate()
            wsl_path = wsl_path_bytes.decode("utf-8", errors="ignore").strip()
            return web.json_response({"path": wsl_path})

        # 2) macOS (Finder) 및 일반 데스크톱 환경 fallback
        patterns = " ".join(f"*{e} *{e.upper()}" for e in extensions)
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-c", TK_DIALOG, current_dir, patterns, title, label,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        path, err = await process.communicate()
        if process.returncode != 0:
            err_msg = err.decode("utf-8", errors="ignore").strip()
            print(f"[BF Load] Tk dialog error: {err_msg}")
            return web.json_response({"error": "File dialog failed."}, status=500)
        return web.json_response({"path": path.decode()})
    except Exception as e:
        traceback.print_exc()
        return web.json_response({"error": f"Server exception: {e}"}, status=500)


# Only media files are served, so the preview route can't be used to read other files.
@PromptServer.instance.routes.get("/bf/view_file")
async def view_file(request):
    path = clean_path(request.query.get("path", ""))
    if not path.lower().endswith(IMAGE_EXTENSIONS + VIDEO_EXTENSIONS + AUDIO_EXTENSIONS) or not os.path.isfile(path):
        return web.Response(status=404)
    return web.FileResponse(path)