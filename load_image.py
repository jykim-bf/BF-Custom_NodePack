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
from comfy_api.latest import io
from server import PromptServer

EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff")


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
        stat = os.stat(clean_path(image))
        return stat.st_mtime_ns, stat.st_size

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


WIN_DIALOG_PS_TEMPLATE = """
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Win32Focus {{
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
    [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
    public static void ForceForeground(IntPtr hWnd) {{
        IntPtr fg = GetForegroundWindow();
        uint pid;
        uint fgThread = GetWindowThreadProcessId(fg, out pid);
        uint curThread = GetCurrentThreadId();
        if (fgThread != curThread) {{
            AttachThreadInput(fgThread, curThread, true);
            BringWindowToTop(hWnd);
            SetForegroundWindow(hWnd);
            AttachThreadInput(fgThread, curThread, false);
        }} else {{
            BringWindowToTop(hWnd);
            SetForegroundWindow(hWnd);
        }}
    }}
}}
"@

$initDir = {init_dir_literal}
$owner = New-Object System.Windows.Forms.Form
$owner.TopMost = $true
$owner.StartPosition = 'Manual'
$owner.Location = New-Object System.Drawing.Point(-32000, -32000)
$owner.Show()
[Win32Focus]::ForceForeground($owner.Handle)

$dlg = New-Object System.Windows.Forms.OpenFileDialog
$dlg.Title = 'Choose Image'
$dlg.Filter = 'Image Files|*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif;*.tif;*.tiff|All Files|*.*'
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
path = filedialog.askopenfilename(parent=root, title="Choose Image", initialdir=init_dir, filetypes=[("Images", sys.argv[2])])
sys.stdout.buffer.write(os.path.normpath(path).encode() if path else b"")
"""


@PromptServer.instance.routes.post("/bf/choose_image")
async def choose_image(request):
    try:
        body = await request.json()
        raw_image = clean_path(body.get("image", ""))
        current_dir = os.path.dirname(raw_image) if raw_image else ""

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
            ps_script = WIN_DIALOG_PS_TEMPLATE.format(init_dir_literal=ps_literal)
            encoded_cmd = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")

            process = await asyncio.create_subprocess_exec(
                ps_exe, "-NoProfile", "-STA", "-EncodedCommand", encoded_cmd,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            win_path_bytes, err_bytes = await process.communicate()
            if process.returncode != 0:
                err_msg = err_bytes.decode("utf-8", errors="ignore").strip()
                print(f"[BF_LoadImage] PowerShell dialog error: {err_msg}")
                return web.json_response({"error": f"Windows dialog failed: {err_msg}"}, status=500)

            win_path = win_path_bytes.decode("utf-8", errors="ignore").strip()
            if not win_path:
                return web.json_response({"image": ""})

            proc_u = await asyncio.create_subprocess_exec(
                wslpath_exe, "-u", win_path,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            wsl_path_bytes, _ = await proc_u.communicate()
            wsl_path = wsl_path_bytes.decode("utf-8", errors="ignore").strip()
            return web.json_response({"image": wsl_path})

        # 2) macOS (Finder) 및 일반 데스크톱 환경 fallback
        patterns = " ".join(f"*{e} *{e.upper()}" for e in EXTENSIONS)
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-c", TK_DIALOG, current_dir, patterns,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        path, err = await process.communicate()
        if process.returncode != 0:
            err_msg = err.decode("utf-8", errors="ignore").strip()
            print(f"[BF_LoadImage] Tk dialog error: {err_msg}")
            return web.json_response({"error": "File dialog failed."}, status=500)
        return web.json_response({"image": path.decode()})
    except Exception as e:
        traceback.print_exc()
        return web.json_response({"error": f"Server exception: {e}"}, status=500)


@PromptServer.instance.routes.get("/bf/view_image")
async def view_image(request):
    path = clean_path(request.query.get("image", ""))
    if not path.lower().endswith(EXTENSIONS) or not os.path.isfile(path):
        return web.Response(status=404)
    return web.FileResponse(path)