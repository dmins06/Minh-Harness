"""Desktop API GUI adapter (http://gui.local:8000) via Harbor BaseEnvironment.

Reads `/app/.gui_token` strictly inside the task container process (never logs or
exposes the token to prompts or trajectories). Discovers `/openapi.json` schema
dynamically when available rather than guessing undocumented JSON field names.
Never accesses business backend databases, seeds, or DOM directly.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shlex
import tempfile
from pathlib import Path
from typing import Any

from harbor.environments.base import BaseEnvironment

from .gui_x11 import (
    compute_visual_fingerprint,
    prepare_gui_image,
    visual_screen_changed,
)


DESKTOP_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "desktop_screenshot",
            "description": (
                "Fetch a screenshot from the virtual desktop API "
                "(GET http://gui.local:8000/v1/screenshot using Bearer token from /app/.gui_token) "
                "and attach it for visual inspection. Also discovers the live /v1/action "
                "schema from /openapi.json on first call. Use `crop_box` to zoom in on "
                "stamps, signatures, or small text, and `draw_grid: true` for 100px coordinates."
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
                        "description": "If true, draw a 100px coordinate grid on the returned screenshot.",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_action",
            "description": (
                "Send a mouse or keyboard action to the virtual desktop API "
                "(POST http://gui.local:8000/v1/action with Bearer token from /app/.gui_token). "
                "Supported actions: click, double_click, drag, type, key, scroll, wait. "
                "Captures a fresh screenshot afterwards by default so you can verify UI state."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "click",
                            "double_click",
                            "drag",
                            "type",
                            "key",
                            "scroll",
                            "wait",
                        ],
                        "description": "Desktop action type.",
                    },
                    "x": {"type": "integer", "description": "X coordinate in pixels (for click/double_click/drag/scroll; scroll defaults to 640)."},
                    "y": {"type": "integer", "description": "Y coordinate in pixels (for click/double_click/drag/scroll; scroll defaults to 360)."},
                    "to_x": {"type": "integer", "description": "End X coordinate for 'drag'."},
                    "to_y": {"type": "integer", "description": "End Y coordinate for 'drag'."},
                    "text": {"type": "string", "description": "Text to type for 'type' action."},
                    "key": {"type": "string", "description": "Single key or '+' combo for 'key' action (e.g. 'Tab', 'Return', 'ctrl+f'); automatically converted to `keys` list."},
                    "keys": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of keys for 'key' action (e.g. ['Tab'] or ['ctrl', 'f']).",
                    },
                    "dy": {"type": "integer", "description": "Vertical scroll wheel notches in [-10, 10], non-zero: POSITIVE (+1..+10) scrolls DOWN, NEGATIVE (-1..-10) scrolls UP (default +5)."},
                    "delta_y": {"type": "integer", "description": "Alias for `dy` in 'scroll' (positive=down, negative=up, clamped to [-10, 10])."},
                    "seconds": {"type": "number", "description": "Duration in seconds for 'wait'."},
                    "button": {"type": "string", "description": "Mouse button (e.g. 'left', 'right')."},
                    "raw_payload": {
                        "type": "object",
                        "description": "Optional raw JSON body to POST directly to /v1/action if needed to match discovered OpenAPI schema.",
                    },
                    "capture_after": {
                        "type": "boolean",
                        "description": "Fetch a fresh screenshot after the action (default true).",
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

# Short UI-only sequences reduce model round trips for deterministic input gestures.
DESKTOP_TOOL_DEFINITIONS.append({
    "type": "function",
    "function": {
        "name": "desktop_sequence",
        "description": "Execute 2-4 already-planned mouse/keyboard gestures, capture final screenshot. Prefer for click a known input + type + Enter, or repeated PDF zoom keys. Never chain business submissions or navigate then click unknown coordinates; stop at any screen needing a new visual decision. No raw payloads.",
        "parameters": {
            "type": "object",
            "properties": {
                "actions": {
                    "type": "array", "minItems": 2, "maxItems": 4,
                    "items": {
                        "type": "object",
                        "properties": {
                            "action": {"type": "string", "enum": ["click", "key", "type", "wait"]},
                            "x": {"type": "integer"}, "y": {"type": "integer"},
                            "keys": {"type": "array", "items": {"type": "string"}},
                            "text": {"type": "string"}, "seconds": {"type": "number"}
                        },
                        "required": ["action"], "additionalProperties": False
                    }
                },
                "screen_observation": {"type": "string", "description": "Facts read in current screenshot, including policy/evidence relevant to actions."}
            },
            "required": ["actions", "screen_observation"]
        }
    }
})

# Executed inside the task container; reads /app/.gui_token privately.
_DESKTOP_HELPER_SCRIPT = r"""
import json, sys, urllib.error, urllib.request

cfg = json.loads(sys.stdin.read())
base_url = cfg["base_url"].rstrip("/")
token_file = cfg["token_file"]
try:
    with open(token_file, "r", encoding="utf-8") as tf:
        token = tf.read().strip()
except OSError as exc:
    print(json.dumps({"ok": False, "error": f"Cannot read {token_file}: {exc}"}))
    sys.exit(0)

headers = {"Authorization": f"Bearer {token}"}
mode = cfg["mode"]
timeout_sec = int(cfg.get("timeout_sec") or 20)

if mode == "screenshot":
    req = urllib.request.Request(f"{base_url}/v1/screenshot", headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read(20_000_000)
            with open(cfg["save_to"], "wb") as out_f:
                out_f.write(raw)
            print(json.dumps({"ok": True, "status_code": resp.status, "size_bytes": len(raw)}))
    except urllib.error.HTTPError as err:
        body = err.read(2000).decode("utf-8", errors="replace") if err.fp else ""
        print(json.dumps({"ok": False, "status_code": err.code, "error": f"HTTP {err.code}: {body}"}))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))

elif mode == "openapi":
    req = urllib.request.Request(f"{base_url}/openapi.json", headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read(200_000).decode("utf-8", errors="replace")
            print(json.dumps({"ok": True, "openapi": json.loads(raw)}))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))

elif mode == "action":
    body_bytes = json.dumps(cfg["payload"], ensure_ascii=False).encode("utf-8")
    headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(f"{base_url}/v1/action", data=body_bytes, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read(50_000).decode("utf-8", errors="replace")
            print(json.dumps({"ok": True, "status_code": resp.status, "body": raw[:2000]}))
    except urllib.error.HTTPError as err:
        body = err.read(4000).decode("utf-8", errors="replace") if err.fp else ""
        print(json.dumps({"ok": False, "status_code": err.code, "error": f"HTTP {err.code}", "detail": body}))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
"""


def _summarize_action_schema(openapi: dict[str, Any]) -> dict[str, Any]:
    """Extract /v1/action request schema summary from OpenAPI JSON."""
    paths = openapi.get("paths") or {}
    action_post = (paths.get("/v1/action") or {}).get("post") or {}
    req_body = action_post.get("requestBody") or {}
    content = (req_body.get("content") or {}).get("application/json") or {}
    schema = content.get("schema") or {}
    components = (openapi.get("components") or {}).get("schemas") or {}

    def resolve(node: Any, depth: int = 0) -> Any:
        if depth > 4:
            return node
        if isinstance(node, dict):
            if "$ref" in node:
                ref_name = str(node["$ref"]).rsplit("/", 1)[-1]
                if ref_name in components:
                    return resolve(components[ref_name], depth + 1)
            return {k: resolve(v, depth + 1) for k, v in node.items()}
        if isinstance(node, list):
            return [resolve(v, depth + 1) for v in node]
        return node

    resolved = resolve(schema)
    return {"v1_action_schema": resolved}


def _detect_action_key_name(schema_summary: dict[str, Any] | None) -> str:
    """Verified against live http://gui.local:8000/v1/action: default key is 'type'."""
    if not schema_summary:
        return "type"
    dumped = json.dumps(schema_summary)
    if '"action"' in dumped and '"type"' not in dumped:
        return "action"
    return "type"


class DesktopApiGuiAdapter:
    """Executes Desktop API screenshot/action calls strictly via BaseEnvironment."""

    def __init__(
        self,
        environment: BaseEnvironment,
        *,
        base_url: str = "http://gui.local:8000",
        token_file: str = "/app/.gui_token",
    ) -> None:
        self.environment = environment
        self.base_url = base_url
        self.token_file = token_file
        self._schema_checked = False
        self._schema_summary: dict[str, Any] | None = None
        self._last_screen_fp: bytes | None = None
        self._rejected_payloads: dict[str, str] = {}

    async def _run_helper(self, cfg: dict[str, Any], timeout_sec: int = 25) -> dict[str, Any]:
        payload_b64 = base64.b64encode(
            json.dumps(cfg, ensure_ascii=False).encode("utf-8")
        ).decode("ascii")
        script_b64 = base64.b64encode(_DESKTOP_HELPER_SCRIPT.encode("utf-8")).decode("ascii")
        cmd = (
            "python3 -c "
            + shlex.quote(
                f"import base64, subprocess, sys; "
                f"p = subprocess.run([sys.executable, '-c', base64.b64decode('{script_b64}').decode()], "
                f"input=base64.b64decode('{payload_b64}'), capture_output=True); "
                f"sys.stdout.buffer.write(p.stdout); sys.stderr.buffer.write(p.stderr); "
                f"sys.exit(p.returncode)"
            )
        )
        res = await self.environment.exec(cmd, timeout_sec=timeout_sec)
        raw = (res.stdout or "").strip()
        try:
            return json.loads(raw)
        except Exception:
            return {
                "ok": False,
                "error": f"Desktop helper failed (rc={res.return_code}): {(raw + ' ' + (res.stderr or ''))[:400]}",
            }

    async def discover_schema(self) -> dict[str, Any] | None:
        if self._schema_checked:
            return self._schema_summary
        self._schema_checked = True
        res = await self._run_helper(
            {
                "mode": "openapi",
                "base_url": self.base_url,
                "token_file": self.token_file,
            },
            timeout_sec=15,
        )
        if res.get("ok") and isinstance(res.get("openapi"), dict):
            self._schema_summary = _summarize_action_schema(res["openapi"])
        return self._schema_summary

    async def screenshot(
        self,
        *,
        crop_box: list[int] | None = None,
        draw_grid: bool = True,
    ) -> dict[str, Any]:
        include_schema = not self._schema_checked
        schema_info = await self.discover_schema()

        remote_png = "/tmp/minh_desktop_screen.png"
        res = await self._run_helper(
            {
                "mode": "screenshot",
                "base_url": self.base_url,
                "token_file": self.token_file,
                "save_to": remote_png,
            },
            timeout_sec=25,
        )
        if not res.get("ok"):
            return res

        with tempfile.TemporaryDirectory(prefix="minh_desktop_") as tmpdir:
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
            f"Desktop screenshot crop={crop_box} ({w}x{h} from {orig_w}x{orig_h})"
            if crop_box
            else f"Desktop screenshot ({orig_w}x{orig_h}, grid={draw_grid}, changed={screen_changed})"
        )
        out: dict[str, Any] = {
            "ok": True,
            "screen_size": [orig_w, orig_h],
            "sent_size": [w, h],
            "crop_box": crop_box,
            "draw_grid": draw_grid,
            "screen_hash": screen_hash,
            "screen_changed": screen_changed,
            "_image_attachments": [{"label": label, "data_url": data_url}],
        }
        if include_schema and schema_info:
            out["discovered_action_schema"] = schema_info
        return out

    def _build_payload(
        self,
        *,
        action: str,
        x: int | None = None,
        y: int | None = None,
        to_x: int | None = None,
        to_y: int | None = None,
        end_x: int | None = None,
        end_y: int | None = None,
        text: str | None = None,
        key: str | None = None,
        keys: list[str] | None = None,
        dy: int | None = None,
        delta_x: int | None = None,
        delta_y: int | None = None,
        seconds: float | None = None,
        button: str | None = None,
        raw_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if isinstance(raw_payload, dict) and raw_payload:
            return dict(raw_payload)
        key_name = _detect_action_key_name(self._schema_summary)
        payload: dict[str, Any] = {key_name: action}
        if action == "scroll":
            # Verified against live http://gui.local:8000/v1/action:
            # scroll requires ['dy', 'x', 'y'], dy in [-10, 10] non-zero, positive=DOWN, negative=UP
            payload["x"] = int(x) if x is not None else 640
            payload["y"] = int(y) if y is not None else 360
            scroll_dy = dy if dy is not None else delta_y
            if scroll_dy is None:
                scroll_dy = 5
            else:
                scroll_dy = int(scroll_dy)
                if scroll_dy > 10:
                    scroll_dy = 10
                elif scroll_dy < -10:
                    scroll_dy = -10
            payload["dy"] = scroll_dy
            return payload
        if action == "drag":
            # Verified against live http://gui.local:8000/v1/action: drag requires ['to_x', 'to_y', 'x', 'y']
            if x is not None:
                payload["x"] = int(x)
            if y is not None:
                payload["y"] = int(y)
            tx = to_x if to_x is not None else end_x
            ty = to_y if to_y is not None else end_y
            if tx is not None:
                payload["to_x"] = int(tx)
            if ty is not None:
                payload["to_y"] = int(ty)
            if button is not None:
                payload["button"] = str(button)
            return payload
        if x is not None:
            payload["x"] = int(x)
        if y is not None:
            payload["y"] = int(y)
        if text is not None:
            payload["text"] = str(text)
        if action == "key":
            # Verified against live http://gui.local:8000/v1/action:
            # keys uses lowercase names (enter, tab, esc, backspace, pagedown, ... or punctuation like '-')
            _key_aliases = {
                "return": "enter",
                "next": "pagedown",
                "prior": "pageup",
                "page_down": "pagedown",
                "page_up": "pageup",
                "escape": "esc",
                "minus": "-",
                "plus": "+",
                "equal": "=",
                "control_l": "ctrl",
                "control_r": "ctrl",
                "alt_l": "alt",
                "shift_l": "shift",
            }
            raw_keys: list[str] = []
            if isinstance(keys, list) and keys:
                raw_keys = [str(k).strip() for k in keys if str(k).strip()]
            elif key is not None:
                raw_keys = [p.strip() for p in str(key).split("+") if p.strip()]
            payload["keys"] = [
                _key_aliases.get(k.lower(), k.lower() if len(k) > 1 else k)
                for k in raw_keys
            ]
        elif key is not None:
            payload["key"] = str(key)
        if seconds is not None:
            payload["seconds"] = float(seconds)
        if button is not None:
            payload["button"] = str(button)
        return payload

    async def action(
        self,
        *,
        action: str,
        x: int | None = None,
        y: int | None = None,
        to_x: int | None = None,
        to_y: int | None = None,
        end_x: int | None = None,
        end_y: int | None = None,
        text: str | None = None,
        key: str | None = None,
        keys: list[str] | None = None,
        dy: int | None = None,
        delta_x: int | None = None,
        delta_y: int | None = None,
        seconds: float | None = None,
        button: str | None = None,
        raw_payload: dict[str, Any] | None = None,
        capture_after: bool = True,
        draw_grid: bool = True,
    ) -> dict[str, Any]:
        await self.discover_schema()
        payload = self._build_payload(
            action=action,
            x=x,
            y=y,
            to_x=to_x,
            to_y=to_y,
            end_x=end_x,
            end_y=end_y,
            text=text,
            key=key,
            keys=keys,
            dy=dy,
            delta_x=delta_x,
            delta_y=delta_y,
            seconds=seconds,
            button=button,
            raw_payload=raw_payload,
        )

        # Pre-send validation against verified Desktop API schema
        if action == "drag":
            missing = [k for k in ("x", "y", "to_x", "to_y") if k not in payload]
            if missing:
                return {
                    "ok": False,
                    "error": f"Local validation failed: drag requires {missing}",
                }
        elif action == "scroll":
            if payload.get("dy") == 0:
                return {
                    "ok": False,
                    "error": "Local validation failed: scroll `dy` must be non-zero",
                }
        elif action == "key":
            if not payload.get("keys"):
                return {
                    "ok": False,
                    "error": "Local validation failed: key requires non-empty `keys` list",
                }

        # Never resend an identical payload already rejected with HTTP 400
        payload_key = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        if payload_key in self._rejected_payloads:
            return {
                "ok": False,
                "status_code": 400,
                "error": "Repeated rejected payload blocked locally",
                "detail": (
                    f"This exact payload was already rejected with HTTP 400 "
                    f"({self._rejected_payloads[payload_key]}). Change action or parameters."
                ),
            }

        res = await self._run_helper(
            {
                "mode": "action",
                "base_url": self.base_url,
                "token_file": self.token_file,
                "payload": payload,
            },
            timeout_sec=25,
        )
        if not res.get("ok"):
            if res.get("status_code") == 400:
                self._rejected_payloads[payload_key] = str(
                    res.get("detail") or res.get("error") or "HTTP 400"
                )[:200]
            if self._schema_summary:
                res["discovered_action_schema"] = self._schema_summary
            return res

        out: dict[str, Any] = {
            "ok": True,
            "action": action,
            "status_code": res.get("status_code"),
            "body": res.get("body"),
        }
        if capture_after:
            shot = await self.screenshot(draw_grid=draw_grid)
            if shot.get("ok"):
                for field in ("sent_size", "crop_box", "draw_grid"):
                    out[field] = shot[field]
                out["screen_size"] = shot["screen_size"]
                out["screen_hash"] = shot["screen_hash"]
                out["screen_changed"] = shot["screen_changed"]
                out["_image_attachments"] = shot["_image_attachments"]
            else:
                out["screenshot_error"] = shot.get("error")
        return out
