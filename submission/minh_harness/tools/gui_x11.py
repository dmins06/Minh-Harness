"""X11 GUI adapter (DISPLAY=:99) operating strictly via Harbor BaseEnvironment.

All screen captures and mouse/keyboard actions run inside the task container via
`environment.exec` and `environment.download_file`. Never reads hidden seed/DB files.
"""

from __future__ import annotations

import base64
import hashlib
import io
import shlex
import tempfile
from pathlib import Path
from typing import Any

from harbor.environments.base import BaseEnvironment
from PIL import Image, ImageDraw


X11_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "x11_screenshot",
            "description": (
                "Capture a screenshot of the virtual X11 display (DISPLAY=:99, 1280x800) "
                "inside the task container and attach it for visual inspection. "
                "Use `crop_box` to zoom in on small text, stamps, or numbers, and "
                "`draw_grid: true` to see labeled 100px coordinate lines for accurate clicking."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop_box": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "Optional [x1, y1, x2, y2] crop box in screen pixels to zoom in.",
                    },
                    "draw_grid": {
                        "type": "boolean",
                        "description": "If true, draw a subtle 100px coordinate grid on the returned image.",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "x11_action",
            "description": (
                "Perform a mouse or keyboard action on the X11 virtual screen (DISPLAY=:99) "
                "using xdotool (and clipboard paste for Vietnamese diacritics when available). "
                "By default captures a fresh screenshot afterwards so you can verify the UI state."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "click",
                            "double_click",
                            "right_click",
                            "type",
                            "clear_and_type",
                            "key",
                            "scroll",
                            "wait",
                        ],
                        "description": "GUI action to perform on DISPLAY=:99.",
                    },
                    "x": {"type": "integer", "description": "X coordinate in screen pixels."},
                    "y": {"type": "integer", "description": "Y coordinate in screen pixels."},
                    "text": {
                        "type": "string",
                        "description": "Text to type (supports Vietnamese UTF-8).",
                    },
                    "key": {
                        "type": "string",
                        "description": "X11 key or combo, e.g. 'Tab', 'Return', 'ctrl+a', 'BackSpace', 'Escape'.",
                    },
                    "direction": {
                        "type": "string",
                        "enum": ["up", "down"],
                        "description": "Scroll direction for 'scroll' action (default 'down').",
                    },
                    "scroll_steps": {
                        "type": "integer",
                        "description": "Number of scroll wheel clicks (1 to 15, default 3).",
                    },
                    "wait_sec": {
                        "type": "number",
                        "description": "Seconds to wait for 'wait' action (0.1 to 5.0, default 0.8).",
                    },
                    "capture_after": {
                        "type": "boolean",
                        "description": "Capture and attach a fresh screenshot after the action (default true).",
                    },
                    "draw_grid": {
                        "type": "boolean",
                        "description": "Overlay 100px coordinate grid on the post-action screenshot.",
                    },
                },
                "required": ["action"],
            },
        },
    },
]


def compute_visual_fingerprint(local_png: Path) -> bytes:
    """Return a 64x36 grayscale thumbnail to ignore tiny cursor/caret pixel noise."""
    with Image.open(local_png) as raw_img:
        thumb = raw_img.convert("L").resize((64, 36), Image.Resampling.BILINEAR)
        return thumb.tobytes()


def visual_screen_changed(prev_fp: bytes | None, curr_fp: bytes, *, threshold: float = 0.15) -> bool:
    """Return True if mean absolute grayscale difference exceeds threshold.

    0.15 ignores tiny mouse-cursor shifts (~0.02) while detecting small UI updates
    such as Chromium's Find bar, input focus, or typing inside a form field.
    """
    if prev_fp is None or len(prev_fp) != len(curr_fp):
        return True
    diff = sum(abs(a - b) for a, b in zip(prev_fp, curr_fp)) / float(len(curr_fp))
    return diff >= threshold


def prepare_gui_image(
    local_png: Path,
    *,
    crop_box: list[int] | None = None,
    draw_grid: bool = False,
    max_dim: int = 1600,
) -> tuple[str, int, int, tuple[int, int]]:
    """Load PNG, optionally crop/zoom or draw 50px/100px coordinate grid, return data URL."""
    with Image.open(local_png) as raw_img:
        img = raw_img.convert("RGB")
        orig_w, orig_h = img.size

        if crop_box and len(crop_box) == 4:
            x1, y1, x2, y2 = (int(v) for v in crop_box)
            x1 = max(0, min(x1, orig_w - 1))
            y1 = max(0, min(y1, orig_h - 1))
            x2 = max(x1 + 1, min(x2, orig_w))
            y2 = max(y1 + 1, min(y2, orig_h))
            img = img.crop((x1, y1, x2, y2))
            # Upscale small crops for legibility
            cw, ch = img.size
            if max(cw, ch) < 900:
                scale = min(2.5, 900.0 / float(max(cw, ch)))
                img = img.resize(
                    (max(1, int(cw * scale)), max(1, int(ch * scale))),
                    Image.Resampling.LANCZOS,
                )
        elif draw_grid:
            draw = ImageDraw.Draw(img)
            # Subtle 50px minor lines + high-contrast labeled 100px major lines on all 4 edges
            for gx in range(50, orig_w, 50):
                is_major = gx % 100 == 0
                color = (220, 40, 40) if is_major else (235, 185, 185)
                draw.line([(gx, 0), (gx, orig_h)], fill=color, width=1)
                if is_major:
                    label = str(gx)
                    draw.rectangle([gx + 1, 1, gx + 28, 15], fill=(255, 255, 255), outline=(220, 40, 40))
                    draw.text((gx + 3, 3), label, fill=(200, 0, 0))
                    draw.rectangle([gx + 1, orig_h - 16, gx + 28, orig_h - 2], fill=(255, 255, 255), outline=(220, 40, 40))
                    draw.text((gx + 3, orig_h - 14), label, fill=(200, 0, 0))
            for gy in range(50, orig_h, 50):
                is_major = gy % 100 == 0
                color = (220, 40, 40) if is_major else (235, 185, 185)
                draw.line([(0, gy), (orig_w, gy)], fill=color, width=1)
                if is_major:
                    label = str(gy)
                    draw.rectangle([1, gy + 1, 28, gy + 15], fill=(255, 255, 255), outline=(220, 40, 40))
                    draw.text((3, gy + 3), label, fill=(200, 0, 0))
                    draw.rectangle([orig_w - 29, gy + 1, orig_w - 2, gy + 15], fill=(255, 255, 255), outline=(220, 40, 40))
                    draw.text((orig_w - 27, gy + 3), label, fill=(200, 0, 0))

        w, h = img.size
        if max(w, h) > max_dim:
            scale = max_dim / float(max(w, h))
            img = img.resize(
                (max(1, int(w * scale)), max(1, int(h * scale))),
                Image.Resampling.LANCZOS,
            )
            w, h = img.size

        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}", w, h, (orig_w, orig_h)


def _build_x11_type_command(text: str) -> str:
    """Type text on DISPLAY=:99 with UTF-8/Vietnamese support via xclip/xsel or xdotool."""
    text_b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    has_non_ascii = any(ord(ch) > 127 for ch in text)
    if has_non_ascii:
        # Prefer clipboard paste for reliable Vietnamese diacritics; fallback to xdotool type
        return (
            f"TEXT=$(python3 -c \"import base64; print(base64.b64decode('{text_b64}').decode('utf-8'), end='')\"); "
            "if command -v xclip >/dev/null 2>&1; then "
            "printf '%s' \"$TEXT\" | DISPLAY=:99 xclip -selection clipboard && "
            "DISPLAY=:99 xdotool key --clearmodifiers ctrl+v; "
            "elif command -v xsel >/dev/null 2>&1; then "
            "printf '%s' \"$TEXT\" | DISPLAY=:99 xsel --clipboard --input && "
            "DISPLAY=:99 xdotool key --clearmodifiers ctrl+v; "
            "else "
            "DISPLAY=:99 xdotool type --clearmodifiers --delay 25 -- \"$TEXT\"; "
            "fi"
        )
    return f"DISPLAY=:99 xdotool type --clearmodifiers --delay 20 -- {shlex.quote(text)}"


class X11GuiAdapter:
    """Executes X11 screenshots and mouse/keyboard actions via BaseEnvironment."""

    def __init__(self, environment: BaseEnvironment, *, display: str = ":99") -> None:
        self.environment = environment
        self.display = display
        self._last_screen_fp: bytes | None = None

    async def screenshot(
        self,
        *,
        crop_box: list[int] | None = None,
        draw_grid: bool = False,
    ) -> dict[str, Any]:
        remote_png = "/tmp/minh_x11_screen.png"
        cmd = (
            f"DISPLAY={shlex.quote(self.display)} import -window root {shlex.quote(remote_png)} "
            f"&& test -s {shlex.quote(remote_png)}"
        )
        res = await self.environment.exec(cmd, timeout_sec=20)
        if res.return_code != 0:
            return {
                "ok": False,
                "error": f"X11 screenshot failed (rc={res.return_code}): {(res.stderr or res.stdout or '')[:400]}",
            }
        with tempfile.TemporaryDirectory(prefix="minh_x11_") as tmpdir:
            local = Path(tmpdir) / "screen.png"
            await self.environment.download_file(remote_png, local)
            screen_hash = hashlib.sha256(local.read_bytes()).hexdigest()[:12]
            curr_fp = compute_visual_fingerprint(local)
            data_url, w, h, (orig_w, orig_h) = prepare_gui_image(
                local, crop_box=crop_box, draw_grid=draw_grid
            )

        screen_changed = visual_screen_changed(self._last_screen_fp, curr_fp)
        if not crop_box:
            self._last_screen_fp = curr_fp

        label = (
            f"X11 screenshot crop={crop_box} ({w}x{h} from {orig_w}x{orig_h})"
            if crop_box
            else f"X11 screenshot ({orig_w}x{orig_h}, grid={draw_grid}, changed={screen_changed})"
        )
        return {
            "ok": True,
            "screen_size": [orig_w, orig_h],
            "sent_size": [w, h],
            "crop_box": crop_box,
            "draw_grid": draw_grid,
            "screen_hash": screen_hash,
            "screen_changed": screen_changed,
            "_image_attachments": [{"label": label, "data_url": data_url}],
        }

    async def action(
        self,
        *,
        action: str,
        x: int | None = None,
        y: int | None = None,
        text: str | None = None,
        key: str | None = None,
        direction: str = "down",
        scroll_steps: int = 3,
        wait_sec: float = 0.8,
        capture_after: bool = True,
        draw_grid: bool = False,
    ) -> dict[str, Any]:
        d = shlex.quote(self.display)
        act = action.strip().lower()
        parts: list[str] = []

        if act in ("click", "double_click", "right_click"):
            if x is None or y is None:
                return {"ok": False, "error": f"{act} requires x and y coordinates"}
            btn = 3 if act == "right_click" else 1
            repeat = " --repeat 2 --delay 80" if act == "double_click" else ""
            parts.append(
                f"DISPLAY={d} xdotool mousemove --sync {int(x)} {int(y)} click{repeat} {btn}"
            )
        elif act == "type":
            if text is None:
                return {"ok": False, "error": "type action requires 'text'"}
            parts.append(_build_x11_type_command(str(text)))
        elif act == "clear_and_type":
            if text is None:
                return {"ok": False, "error": "clear_and_type action requires 'text'"}
            if x is not None and y is not None:
                parts.append(f"DISPLAY={d} xdotool mousemove --sync {int(x)} {int(y)} click 1")
                parts.append("sleep 0.1")
            parts.append(f"DISPLAY={d} xdotool key --clearmodifiers ctrl+a BackSpace")
            parts.append("sleep 0.1")
            parts.append(_build_x11_type_command(str(text)))
        elif act == "key":
            if not key:
                return {"ok": False, "error": "key action requires 'key'"}
            parts.append(f"DISPLAY={d} xdotool key --clearmodifiers {shlex.quote(str(key))}")
        elif act == "scroll":
            btn = 4 if direction == "up" else 5
            steps = max(1, min(int(scroll_steps), 15))
            if x is not None and y is not None:
                parts.append(f"DISPLAY={d} xdotool mousemove --sync {int(x)} {int(y)}")
            parts.append(f"DISPLAY={d} xdotool click --repeat {steps} --delay 40 {btn}")
        elif act == "wait":
            secs = max(0.1, min(float(wait_sec), 5.0))
            parts.append(f"sleep {secs:.2f}")
        else:
            return {"ok": False, "error": f"Unsupported X11 action: {action!r}"}

        if act != "wait":
            parts.append("sleep 0.35")

        cmd = " && ".join(parts)
        res = await self.environment.exec(cmd, timeout_sec=25)
        if res.return_code != 0:
            return {
                "ok": False,
                "action": act,
                "error": f"xdotool failed (rc={res.return_code}): {(res.stderr or res.stdout or '')[:400]}",
            }

        out: dict[str, Any] = {"ok": True, "action": act}
        if capture_after:
            shot = await self.screenshot(draw_grid=draw_grid)
            if shot.get("ok"):
                out["screen_size"] = shot["screen_size"]
                out["screen_hash"] = shot["screen_hash"]
                out["screen_changed"] = shot["screen_changed"]
                out["_image_attachments"] = shot["_image_attachments"]
            else:
                out["screenshot_error"] = shot.get("error")
        return out
