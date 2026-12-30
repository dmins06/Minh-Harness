"""Task-container tools backed strictly by Harbor BaseEnvironment.

All task operations go through `environment.exec`, `environment.download_file`,
and `environment.upload_file`. Harness-side temporary files live strictly under
the OS temp dir (e.g. `/tmp`) for read-only root filesystem compatibility.

Capabilities in this version:
- File listing, UTF-8 text/CSV/JSON reading and writing.
- Offline XLSX inspection and cell-level editing (`openpyxl`).
- Offline PDF text extraction (`pypdf`) and PDF page rendering (`pypdfium2`).
- Offline image loading/resizing (`Pillow`) for BTC vision models (`image_url`).
- Internal web HTTP client executed inside the task container via `environment.exec`
  with private cookie file loading (never echoed to stdout/prompt/trajectory) and
  non-retry idempotency protection for mutating requests.

Not yet supported:
- GUI Desktop API (`http://gui.local:8000`) and GUI X11 (`DISPLAY=:99`) adapters.
"""

from __future__ import annotations

import base64
import io
import json
import posixpath
import re
import shlex
import tempfile
import time
import asyncio
from pathlib import Path
from typing import Any

import openpyxl
import pypdf
import pypdfium2 as pdfium
from harbor.environments.base import BaseEnvironment
from PIL import Image

from .gui_desktop import DESKTOP_TOOL_DEFINITIONS, DesktopApiGuiAdapter
from .gui_x11 import X11_TOOL_DEFINITIONS, X11GuiAdapter


MAX_OUTPUT_CHARS = 16_000
MAX_CMD_TIMEOUT_SEC = 120
MAX_PDF_RENDER_PAGES = 4
_MUTATING_HTTP_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Inline Python HTTP helper executed inside the task container via environment.exec.
# Reads the session cookie file inside the task process without ever printing it.
_WEB_HELPER_SCRIPT = r"""
import json, sys, urllib.error, urllib.parse, urllib.request

req_cfg = json.loads(sys.stdin.read())
url = req_cfg["url"]
method = req_cfg["method"].upper()
params = req_cfg.get("params") or {}
if params:
    sep = "&" if "?" in url else "?"
    url = url + sep + urllib.parse.urlencode(params, doseq=True)

headers = dict(req_cfg.get("headers") or {})
cookie_file = req_cfg.get("cookie_file")
if cookie_file:
    try:
        with open(cookie_file, "r", encoding="utf-8") as cf:
            cookie_val = cf.read().strip()
        if cookie_val:
            headers["Cookie"] = cookie_val
    except OSError as exc:
        print(json.dumps({"ok": False, "error": f"Cannot read cookie_file {cookie_file}: {exc}"}))
        sys.exit(0)

body_bytes = None
if req_cfg.get("json_body") is not None:
    body_bytes = json.dumps(req_cfg["json_body"], ensure_ascii=False).encode("utf-8")
    headers.setdefault("Content-Type", "application/json; charset=utf-8")
elif req_cfg.get("form_data") is not None:
    body_bytes = urllib.parse.urlencode(req_cfg["form_data"], doseq=True).encode("utf-8")
    headers.setdefault("Content-Type", "application/x-www-form-urlencoded; charset=utf-8")

req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
timeout_sec = int(req_cfg.get("timeout_sec") or 30)
try:
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        safe_headers = {
            k: v for k, v in resp.headers.items()
            if k.lower() not in ("set-cookie", "authorization", "cookie")
        }
        save_to = req_cfg.get("save_to")
        if save_to:
            raw = resp.read(20_000_000)
            import os
            parent = os.path.dirname(save_to)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(save_to, "wb") as out_f:
                out_f.write(raw)
            print(json.dumps({
                "ok": True,
                "status_code": resp.status,
                "final_url": resp.geturl(),
                "headers": safe_headers,
                "saved_to": save_to,
                "size_bytes": len(raw),
            }, ensure_ascii=False))
        else:
            raw = resp.read(5_000_000)
            text = raw.decode("utf-8", errors="replace")
            out_payload = {
                "ok": True,
                "status_code": resp.status,
                "final_url": resp.geturl(),
                "headers": safe_headers,
                "body": text,
            }
            save_tables = req_cfg.get("save_tables_json")
            if save_tables:
                from html.parser import HTMLParser
                import os

                class _TableParser(HTMLParser):
                    def __init__(self):
                        super().__init__()
                        self.tables = []
                        self._in_table = False
                        self._in_row = False
                        self._in_cell = False
                        self._cell_is_th = False
                        self._cur_table = None
                        self._cur_row = []
                        self._cur_links = []
                        self._cur_text = []
                        self._row_has_th = False

                    def handle_starttag(self, tag, attrs):
                        t = tag.lower()
                        ad = dict(attrs)
                        if t == "table":
                            self._in_table = True
                            self._cur_table = {"headers": [], "rows": [], "links": []}
                        elif self._in_table and t == "tr":
                            self._in_row = True
                            self._cur_row = []
                            self._cur_links = []
                            self._row_has_th = False
                        elif self._in_row and t in ("td", "th"):
                            self._in_cell = True
                            self._cell_is_th = (t == "th")
                            if self._cell_is_th:
                                self._row_has_th = True
                            self._cur_text = []
                        elif self._in_cell and t == "a" and ad.get("href"):
                            self._cur_links.append(ad["href"])
                        elif self._in_cell and t == "input" and ad.get("value") is not None and ad.get("type") != "hidden":
                            self._cur_text.append(str(ad["value"]))

                    def handle_data(self, data):
                        if self._in_cell:
                            self._cur_text.append(data)

                    def handle_endtag(self, tag):
                        t = tag.lower()
                        if t in ("td", "th") and self._in_cell:
                            self._cur_row.append(" ".join("".join(self._cur_text).split()))
                            self._in_cell = False
                        elif t == "tr" and self._in_row:
                            if self._cur_row and self._cur_table is not None:
                                if self._row_has_th and not self._cur_table["headers"] and not self._cur_table["rows"]:
                                    self._cur_table["headers"] = self._cur_row
                                else:
                                    self._cur_table["rows"].append(self._cur_row)
                                    self._cur_table["links"].append(self._cur_links)
                            self._in_row = False
                        elif t == "table" and self._in_table:
                            if self._cur_table is not None:
                                self._cur_table["row_count"] = len(self._cur_table["rows"])
                                self.tables.append(self._cur_table)
                            self._in_table = False
                            self._cur_table = None

                tp = _TableParser()
                tp.feed(text)
                parent = os.path.dirname(save_tables)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                with open(save_tables, "w", encoding="utf-8") as tf:
                    json.dump(tp.tables, tf, ensure_ascii=False)
                out_payload["tables_saved_to"] = save_tables
                out_payload["tables_summary"] = [
                    {
                        "headers": tb["headers"],
                        "row_count": tb["row_count"],
                        "sample_rows": tb["rows"][:3],
                    }
                    for tb in tp.tables
                ]
            print(json.dumps(out_payload, ensure_ascii=False))
except urllib.error.HTTPError as err:
    raw = err.read(250_000) if err.fp else b""
    text = raw.decode("utf-8", errors="replace")
    print(json.dumps({
        "ok": False,
        "status_code": err.code,
        "final_url": err.geturl(),
        "body": text,
        "error": f"HTTP {err.code}: {err.reason}",
    }, ensure_ascii=False))
except Exception as exc:
    print(json.dumps({
        "ok": False,
        "error": f"{type(exc).__name__}: {exc}",
        "uncertain_outcome": True,
    }, ensure_ascii=False))
"""


_HTML_NOISE_RE = re.compile(
    r"(?is)<(script|style|svg)\b[^>]*>.*?</\1>"
)


def _strip_html_noise(text: str) -> str:
    """Remove bulky script/style/svg blocks from large HTML pages while keeping forms/tables."""
    if len(text) <= 4000 or "<html" not in text.lower() and "<body" not in text.lower():
        return text
    cleaned = _HTML_NOISE_RE.sub("", text)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    omitted = len(text) - limit
    return f"{text[:limit]}\n... [truncated {omitted} chars]"


def _validate_task_path(path: str) -> str:
    cleaned = path.strip()
    if not cleaned.startswith("/"):
        raise ValueError(f"Task path must be absolute POSIX path, got: {path!r}")
    return posixpath.normpath(cleaned)


def _encode_pil_image(img: Image.Image, *, max_dim: int = 1600) -> tuple[str, int, int]:
    """Resize proportionally if larger than max_dim and return (data_url, w, h)."""
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGB")
    w, h = img.size
    if max(w, h) > max_dim:
        scale = max_dim / float(max(w, h))
        new_size = (max(1, int(w * scale)), max(1, int(h * scale)))
        img = img.resize(new_size, Image.Resampling.LANCZOS)
        w, h = img.size
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}", w, h


_BASE_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": (
                "List files and directories inside the task container at the given "
                "POSIX path (default '/app')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute path inside the task container, e.g. '/app/files'.",
                    },
                    "max_depth": {
                        "type": "integer",
                        "description": "Directory traversal depth (1 to 4, default 3).",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_text_file",
            "description": (
                "Read a UTF-8 text file (CSV, JSON, TXT, MD, etc.) from the task "
                "container by downloading it safely."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute POSIX path of the file inside the task container.",
                    },
                    "max_chars": {
                        "type": "integer",
                        "description": "Maximum characters to return (default 14000).",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_text_file",
            "description": (
                "Write UTF-8 text content to a file inside the task container "
                "(creates parent directories if needed). Never overwrite source files "
                "unless the instruction explicitly requires it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {
                        "type": "string",
                        "description": "Absolute POSIX destination path, e.g. '/app/output/answer.json'.",
                    },
                    "content": {
                        "type": "string",
                        "description": "Full UTF-8 text content to write.",
                    },
                },
                "required": ["target_path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_xlsx",
            "description": (
                "Inspect an Excel (.xlsx) workbook inside the task container offline. "
                "Returns sheet names, dimensions, and all non-empty cell coordinates and values."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute POSIX path to the .xlsx file in the task container.",
                    },
                    "sheet_name": {
                        "type": "string",
                        "description": "Optional specific sheet name to inspect (default: all sheets).",
                    },
                    "max_rows": {
                        "type": "integer",
                        "description": "Maximum rows per sheet to inspect (default 200).",
                    },
                    "max_cols": {
                        "type": "integer",
                        "description": "Maximum columns per sheet to inspect (default 60).",
                    },
                    "export_json_path": {
                        "type": "string",
                        "description": (
                            "Optional path inside the task container (e.g. '/tmp/workbook.json') "
                            "to save all sheets' rows and cell values as UTF-8 JSON so Python "
                            "scripts in run_command can load it directly without manual retyping."
                        ),
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_xlsx",
            "description": (
                "Create a new Excel (.xlsx) workbook offline using harness openpyxl and upload "
                "it to target_path inside the task container (task containers often do NOT have "
                "openpyxl/pandas installed). Preserves exact numeric int/float types. Pass either "
                "`from_json_path` (recommended for computed tables, e.g. '/tmp/out.json' written "
                "by a Python script) or `sheets` directly."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {
                        "type": "string",
                        "description": "Absolute POSIX path for the new .xlsx file, e.g. '/app/output/bang_luong.xlsx'.",
                    },
                    "from_json_path": {
                        "type": "string",
                        "description": (
                            "Optional POSIX path to a JSON file in the task container (e.g. '/tmp/out.json'). "
                            "Accepts: {'sheets': [{'name': 'Sheet1', 'headers': [...], 'rows': [[...]]}]}, "
                            "a 2D array [[header...], [row...]], an array of row objects [{'col': val}, ...], "
                            "or {'SheetName': [[row...]]}."
                        ),
                    },
                    "sheets": {
                        "type": "array",
                        "description": "Optional inline list of sheets: [{'name': 'Sheet1', 'headers': [...], 'rows': [[...]]}].",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "headers": {"type": "array", "items": {}},
                                "rows": {"type": "array", "items": {"type": "array", "items": {}}},
                            },
                        },
                    },
                },
                "required": ["target_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_xlsx_cells",
            "description": (
                "Load an existing .xlsx workbook from the task container, update ONLY "
                "the specified cells while preserving all other cells, sheets, and formatting, "
                "and upload the resulting workbook to target_path."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {
                        "type": "string",
                        "description": "Absolute POSIX path of the source .xlsx file, e.g. '/app/files/data.xlsx'.",
                    },
                    "target_path": {
                        "type": "string",
                        "description": "Absolute POSIX path where the updated .xlsx will be saved, e.g. '/app/output/data.xlsx'.",
                    },
                    "updates": {
                        "type": "object",
                        "description": (
                            "Mapping of sheet_name -> {cell_coordinate: value}. "
                            "Use null to leave/clear a cell."
                        ),
                    },
                },
                "required": ["source_path", "target_path", "updates"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_pdf",
            "description": (
                "Read a PDF file from the task container offline. Extracts text per page "
                "and optionally renders pages to images for visual inspection (useful for "
                "scanned PDFs, tables, stamps, or checkboxes)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute POSIX path to the PDF file.",
                    },
                    "pages": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "Optional 1-indexed page numbers to read (default: all pages for text, max 4 for images).",
                    },
                    "render_images": {
                        "type": "boolean",
                        "description": "If true, render the selected pages to PNG images for visual reading.",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_image",
            "description": (
                "Load an image file (PNG, JPEG, WebP, etc.) from the task container "
                "and attach it for visual reading by the model."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Absolute POSIX path to the image file in the task container.",
                    },
                    "max_dim": {
                        "type": "integer",
                        "description": "Max width/height in pixels before resizing (default 1600).",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_request",
            "description": (
                "Send an HTTP request to an internal web app (e.g. shop.local:8080, "
                "mail.local:8080) from inside the task container, automatically loading "
                "the session cookie from cookie_file without exposing the cookie value. "
                "For mutating requests (POST/PUT/PATCH/DELETE), never retry blindly on "
                "error; check state with GET first to avoid duplicate actions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "Target internal URL, e.g. 'http://shop.local:8080/admin'.",
                    },
                    "method": {
                        "type": "string",
                        "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"],
                        "description": "HTTP method (default 'GET').",
                    },
                    "cookie_file": {
                        "type": "string",
                        "description": "Absolute path to cookie file inside task container (default '/app/.session'). Set empty string to omit.",
                    },
                    "params": {
                        "type": "object",
                        "description": "Optional URL query parameters.",
                    },
                    "form_data": {
                        "type": "object",
                        "description": "Optional form-encoded body fields for POST/PUT.",
                    },
                    "json_body": {
                        "type": "object",
                        "description": "Optional JSON body object for POST/PUT/PATCH.",
                    },
                    "headers": {
                        "type": "object",
                        "description": "Optional extra HTTP headers (do not put cookies here).",
                    },
                    "save_to": {
                        "type": "string",
                        "description": (
                            "Optional absolute POSIX path inside the task container (e.g. '/tmp/attachment.pdf') "
                            "to save binary response bodies such as PDF/image/XLSX web or email attachments."
                        ),
                    },
                    "save_tables_json": {
                        "type": "string",
                        "description": (
                            "Optional POSIX path (e.g. '/tmp/orders_tables.json') to parse and save ALL HTML "
                            "<table> rows and links from the full response (even >500KB pages) as UTF-8 JSON "
                            "[{'headers': [...], 'row_count': N, 'rows': [[...]], 'links': [[...]]}] so Python "
                            "scripts can json.load it directly without writing fragile HTML regexes."
                        ),
                    },
                    "timeout_sec": {
                        "type": "integer",
                        "description": "Request timeout in seconds (1 to 60, default 30).",
                    },
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": (
                "Run a shell command inside the task container via environment.exec. "
                "Useful for Python data processing, CSV/encoding conversion, or inspecting files. "
                "Do not install packages from the network and never echo /app/.session."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute inside the task container.",
                    },
                    "cwd": {
                        "type": "string",
                        "description": "Working directory inside the task container (default '/app').",
                    },
                    "timeout_sec": {
                        "type": "integer",
                        "description": "Timeout in seconds (1 to 120, default 60).",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish_task",
            "description": (
                "Signal that all required outputs and web/application state changes have "
                "been completed and verified. Triggers automated output verification."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {
                        "type": "string",
                        "description": "Concise summary of what was done and verified.",
                    },
                    "output_paths": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of absolute output paths written in the task container.",
                    },
                },
                "required": ["summary"],
            },
        },
    },
]

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    *_BASE_TOOL_DEFINITIONS,
    *X11_TOOL_DEFINITIONS,
    *DESKTOP_TOOL_DEFINITIONS,
]

_TOOL_REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    t["function"]["name"]: tuple(t["function"]["parameters"].get("required") or ())
    for t in TOOL_DEFINITIONS
}

_PROTECTED_CREDENTIAL_FILES = {"/app/.gui_token", "/app/.session"}


def get_tool_definitions_for_mode(gui_mode: str = "none") -> list[dict[str, Any]]:
    """Return only the relevant, policy-compliant tool set for the detected task mode."""
    if gui_mode == "desktop":
        allowed = {"desktop_screenshot", "desktop_action", "desktop_sequence", "write_text_file", "read_text_file", "finish_task"}
    elif gui_mode == "x11":
        allowed = {"x11_screenshot", "x11_action", "write_text_file", "read_text_file", "finish_task"}
    else:
        allowed = {t["function"]["name"] for t in _BASE_TOOL_DEFINITIONS}
    return [t for t in TOOL_DEFINITIONS if t["function"]["name"] in allowed]


def validate_tool_arguments(tool_name: str, arguments: Any) -> str | None:
    """Validate tool name and required arguments before execution."""
    if tool_name not in _TOOL_REQUIRED_FIELDS:
        return f"Unknown tool: {tool_name}"
    if not isinstance(arguments, dict):
        return f"Arguments for {tool_name} must be a JSON object"
    missing = [
        k for k in _TOOL_REQUIRED_FIELDS[tool_name] if k not in arguments or arguments[k] is None
    ]
    if missing:
        return f"Missing required argument(s) for {tool_name}: {', '.join(missing)}"
    return None


class TaskEnvironmentTools:
    """Executes model tool calls against a Harbor BaseEnvironment."""

    def __init__(self, environment: BaseEnvironment, *, gui_mode: str = "none") -> None:
        self.environment = environment
        self.gui_mode = gui_mode
        self.x11 = X11GuiAdapter(environment)
        self.desktop = DesktopApiGuiAdapter(environment)

    async def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        remaining_sec: float | None = None,
    ) -> dict[str, Any]:
        """Validate and dispatch a tool call, returning a JSON-serializable dict."""
        validation_err = validate_tool_arguments(tool_name, arguments)
        if validation_err:
            return {"ok": False, "error": validation_err}

        # Hard compliance guard: never expose credential files or non-GUI channels in GUI tasks
        if tool_name == "read_text_file":
            norm_path = _validate_task_path(str(arguments["path"]))
            if norm_path in _PROTECTED_CREDENTIAL_FILES:
                return {
                    "ok": False,
                    "error": (
                        f"Access denied: {norm_path} is a credential file handled automatically "
                        "by desktop_*/web_request tools. Never read it directly."
                    ),
                }
        if self.gui_mode in ("x11", "desktop") and tool_name in ("web_request", "run_command"):
            return {
                "ok": False,
                "error": (
                    f"GUI-only compliance block: `{tool_name}` is disabled in {self.gui_mode} GUI mode. "
                    "Interact strictly via screenshot/mouse/keyboard tools."
                ),
            }
        budget_timeout = (
            max(5, int(remaining_sec - 10.0)) if remaining_sec is not None else None
        )
        try:
            if tool_name == "list_files":
                return await self.list_files(
                    path=str(arguments.get("path") or "/app"),
                    max_depth=int(arguments.get("max_depth") or 3),
                )
            if tool_name == "read_text_file":
                return await self.read_text_file(
                    path=str(arguments["path"]),
                    max_chars=int(arguments.get("max_chars") or 14_000),
                )
            if tool_name == "write_text_file":
                return await self.write_text_file(
                    target_path=str(arguments["target_path"]),
                    content=str(arguments["content"]),
                )
            if tool_name == "inspect_xlsx":
                return await self.inspect_xlsx(
                    path=str(arguments["path"]),
                    sheet_name=arguments.get("sheet_name"),
                    max_rows=int(arguments.get("max_rows") or 200),
                    max_cols=int(arguments.get("max_cols") or 60),
                    export_json_path=arguments.get("export_json_path"),
                )
            if tool_name == "write_xlsx":
                return await self.write_xlsx(
                    target_path=str(arguments["target_path"]),
                    from_json_path=arguments.get("from_json_path"),
                    sheets=arguments.get("sheets"),
                )
            if tool_name == "update_xlsx_cells":
                return await self.update_xlsx_cells(
                    source_path=str(arguments["source_path"]),
                    target_path=str(arguments["target_path"]),
                    updates=arguments["updates"],
                )
            if tool_name == "read_pdf":
                return await self.read_pdf(
                    path=str(arguments["path"]),
                    pages=arguments.get("pages"),
                    render_images=bool(arguments.get("render_images", False)),
                )
            if tool_name == "inspect_image":
                return await self.inspect_image(
                    path=str(arguments["path"]),
                    max_dim=int(arguments.get("max_dim") or 1600),
                )
            if tool_name == "web_request":
                cookie_file = arguments.get("cookie_file", "/app/.session")
                req_timeout = int(arguments.get("timeout_sec") or 30)
                if budget_timeout is not None:
                    req_timeout = min(req_timeout, budget_timeout)
                return await self.web_request(
                    url=str(arguments["url"]),
                    method=str(arguments.get("method") or "GET"),
                    cookie_file=str(cookie_file) if cookie_file is not None else "",
                    params=arguments.get("params"),
                    form_data=arguments.get("form_data"),
                    json_body=arguments.get("json_body"),
                    headers=arguments.get("headers"),
                    save_to=arguments.get("save_to"),
                    save_tables_json=arguments.get("save_tables_json"),
                    timeout_sec=req_timeout,
                )
            if tool_name == "run_command":
                cmd_timeout = int(arguments.get("timeout_sec") or 60)
                if budget_timeout is not None:
                    cmd_timeout = min(cmd_timeout, budget_timeout)
                return await self.run_command(
                    command=str(arguments["command"]),
                    cwd=str(arguments.get("cwd") or "/app"),
                    timeout_sec=cmd_timeout,
                )
            if tool_name == "x11_screenshot":
                return await self.x11.screenshot(
                    crop_box=arguments.get("crop_box"),
                    draw_grid=bool(arguments.get("draw_grid", False)),
                )
            if tool_name == "x11_action":
                return await self.x11.action(
                    action=str(arguments["action"]),
                    x=arguments.get("x"),
                    y=arguments.get("y"),
                    text=arguments.get("text"),
                    key=arguments.get("key"),
                    direction=str(arguments.get("direction") or "down"),
                    scroll_steps=int(arguments.get("scroll_steps") or 3),
                    wait_sec=float(arguments.get("wait_sec") or 0.8),
                    capture_after=bool(arguments.get("capture_after", True)),
                    draw_grid=bool(arguments.get("draw_grid", False)),
                )
            if tool_name == "desktop_screenshot":
                return await self.desktop.screenshot(
                    crop_box=arguments.get("crop_box"),
                    draw_grid=bool(arguments.get("draw_grid", True)),
                )
            if tool_name == "desktop_sequence":
                actions = arguments.get("actions")
                if not isinstance(actions, list) or not 2 <= len(actions) <= 4:
                    return {"ok": False, "error": "sequence requires 2-4 actions"}
                # Validate the whole sequence before any side effects.
                for action in actions:
                    if not isinstance(action, dict) or action.get("action") not in {"click", "key", "type", "wait"}:
                        return {"ok": False, "error": "unsupported sequence action"}
                    if set(action) - {"action", "x", "y", "keys", "text", "seconds"}:
                        return {"ok": False, "error": "unexpected sequence fields"}
                    kind = action["action"]
                    if kind == "click" and not all(isinstance(action.get(k), int) for k in ("x", "y")):
                        return {"ok": False, "error": "click requires integer x,y"}
                    if kind == "key" and (not isinstance(action.get("keys"), list) or not action["keys"]):
                        return {"ok": False, "error": "key requires nonempty keys"}
                    if kind == "type" and not isinstance(action.get("text"), str):
                        return {"ok": False, "error": "type requires text"}
                    if kind == "wait" and not (isinstance(action.get("seconds"), (int, float)) and 0 <= action["seconds"] <= 2):
                        return {"ok": False, "error": "wait must be 0-2 seconds"}
                start = time.monotonic()
                executed = []
                for index, action in enumerate(actions):
                    remaining = (remaining_sec - (time.monotonic() - start)) if remaining_sec is not None else 30.0
                    if remaining <= 1:
                        return {"ok": False, "error": "sequence deadline", "executed": executed}
                    result = await asyncio.wait_for(self.desktop.action(
                        **action, capture_after=index == len(actions)-1, draw_grid=True
                    ), timeout=min(30.0, remaining))
                    executed.append({"action": action["action"], "ok": bool(result.get("ok"))})
                    if not result.get("ok"):
                        return {**result, "executed": executed, "failed_index": index}
                return {**result, "executed": executed}
            if tool_name == "desktop_action":
                return await self.desktop.action(
                    action=str(arguments["action"]),
                    x=arguments.get("x"),
                    y=arguments.get("y"),
                    to_x=arguments.get("to_x"),
                    to_y=arguments.get("to_y"),
                    end_x=arguments.get("end_x"),
                    end_y=arguments.get("end_y"),
                    text=arguments.get("text"),
                    key=arguments.get("key"),
                    keys=arguments.get("keys"),
                    dy=arguments.get("dy"),
                    delta_x=arguments.get("delta_x"),
                    delta_y=arguments.get("delta_y"),
                    seconds=arguments.get("seconds"),
                    button=arguments.get("button"),
                    raw_payload=arguments.get("raw_payload"),
                    capture_after=bool(arguments.get("capture_after", True)),
                    draw_grid=bool(arguments.get("draw_grid", True)),
                )
            if tool_name == "finish_task":
                return {
                    "ok": True,
                    "finished": True,
                    "summary": str(arguments.get("summary") or ""),
                    "output_paths": list(arguments.get("output_paths") or []),
                }
            return {"ok": False, "error": f"Unknown tool: {tool_name}"}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    async def list_files(self, path: str = "/app", max_depth: int = 3) -> dict[str, Any]:
        target = _validate_task_path(path)
        depth = max(1, min(max_depth, 4))
        cmd = f"find {shlex.quote(target)} -maxdepth {depth} -ls 2>&1"
        res = await self.environment.exec(cmd, timeout_sec=30)
        return {
            "ok": res.return_code == 0,
            "return_code": res.return_code,
            "output": _truncate((res.stdout or "") + (res.stderr or "")),
        }

    async def read_text_file(self, path: str, max_chars: int = 14_000) -> dict[str, Any]:
        target = _validate_task_path(path)
        cap = max(500, min(max_chars, MAX_OUTPUT_CHARS))
        with tempfile.TemporaryDirectory(prefix="minh_read_") as tmpdir:
            local = Path(tmpdir) / "file"
            await self.environment.download_file(target, local)
            raw = local.read_bytes()
        text = raw.decode("utf-8", errors="replace")
        return {
            "ok": True,
            "path": target,
            "size_bytes": len(raw),
            "content": _truncate(text, cap),
        }

    async def write_text_file(self, target_path: str, content: str) -> dict[str, Any]:
        target = _validate_task_path(target_path)
        parent = posixpath.dirname(target)
        if parent and parent != "/":
            mk = await self.environment.exec(
                f"mkdir -p {shlex.quote(parent)}", timeout_sec=15
            )
            if mk.return_code != 0:
                return {
                    "ok": False,
                    "error": f"Failed to create directory {parent}: {mk.stderr or mk.stdout}",
                }
        with tempfile.TemporaryDirectory(prefix="minh_write_") as tmpdir:
            local = Path(tmpdir) / "out.txt"
            local.write_text(content, encoding="utf-8")
            await self.environment.upload_file(local, target)
        return {
            "ok": True,
            "target_path": target,
            "bytes_written": len(content.encode("utf-8")),
        }

    async def inspect_xlsx(
        self,
        path: str,
        sheet_name: str | None = None,
        max_rows: int = 200,
        max_cols: int = 60,
        export_json_path: str | None = None,
    ) -> dict[str, Any]:
        target = _validate_task_path(path)
        export_target: str | None = None
        if export_json_path:
            export_target = _validate_task_path(str(export_json_path))
            if export_target.startswith("/app/files/") or export_target.startswith("/app/du_lieu_cu/"):
                return {
                    "ok": False,
                    "error": f"export_json_path must not write into protected input directories: {export_target}",
                }
        with tempfile.TemporaryDirectory(prefix="minh_xlsx_") as tmpdir:
            local = Path(tmpdir) / "workbook.xlsx"
            await self.environment.download_file(target, local)
            wb = openpyxl.load_workbook(local, data_only=False)
            wb_values = openpyxl.load_workbook(local, data_only=True)
            try:
                sheets_to_read = (
                    [sheet_name] if sheet_name else list(wb.sheetnames)
                )
                sheet_summaries: dict[str, Any] = {}
                export_sheets: dict[str, Any] = {}
                for name in sheets_to_read:
                    if name not in wb.sheetnames:
                        return {
                            "ok": False,
                            "error": f"Sheet {name!r} not found. Available: {wb.sheetnames}",
                        }
                    ws = wb[name]
                    ws_val = wb_values[name]
                    cells: dict[str, Any] = {}
                    r_limit = min(ws.max_row or 0, max_rows)
                    c_limit = min(ws.max_column or 0, max_cols)
                    for r in range(1, r_limit + 1):
                        for c in range(1, c_limit + 1):
                            cell = ws.cell(row=r, column=c)
                            val = cell.value
                            if val is None:
                                continue
                            entry: Any = val
                            if isinstance(val, str) and val.startswith("="):
                                cached = ws_val.cell(row=r, column=c).value
                                entry = {"formula": val, "cached_value": cached}
                            cells[cell.coordinate] = entry
                    sheet_summaries[name] = {
                        "dimensions": ws.dimensions,
                        "max_row": ws.max_row,
                        "max_column": ws.max_column,
                        "non_empty_cells": cells,
                    }
                    if export_target:
                        exp_r = min(ws.max_row or 0, 10000)
                        exp_c = min(ws.max_column or 0, 200)
                        full_rows: list[list[Any]] = []
                        full_cells: dict[str, Any] = {}
                        for r in range(1, exp_r + 1):
                            row_vals: list[Any] = []
                            for c in range(1, exp_c + 1):
                                raw_v = ws.cell(row=r, column=c).value
                                eval_v = ws_val.cell(row=r, column=c).value
                                v = eval_v if (isinstance(raw_v, str) and raw_v.startswith("=") and eval_v is not None) else raw_v
                                if hasattr(v, "isoformat"):
                                    v = v.isoformat()
                                row_vals.append(v)
                                if v is not None:
                                    full_cells[ws.cell(row=r, column=c).coordinate] = v
                            full_rows.append(row_vals)
                        export_sheets[name] = {
                            "dimensions": ws.dimensions,
                            "max_row": ws.max_row,
                            "max_column": ws.max_column,
                            "rows": full_rows,
                            "cells": full_cells,
                        }
                if export_target:
                    exp_parent = posixpath.dirname(export_target)
                    if exp_parent and exp_parent != "/":
                        await self.environment.exec(
                            f"mkdir -p {shlex.quote(exp_parent)}", timeout_sec=15
                        )
                    local_json = Path(tmpdir) / "export.json"
                    local_json.write_text(
                        json.dumps(
                            {"path": target, "sheet_names": list(wb.sheetnames), "sheets": export_sheets},
                            ensure_ascii=False,
                            default=str,
                        ),
                        encoding="utf-8",
                    )
                    await self.environment.upload_file(local_json, export_target)
                res_obj: dict[str, Any] = {
                    "ok": True,
                    "path": target,
                    "sheet_names": list(wb.sheetnames),
                    "sheets": sheet_summaries,
                }
                if export_target:
                    res_obj["exported_json_path"] = export_target
                return res_obj
            finally:
                wb.close()
                wb_values.close()

    @staticmethod
    def _normalize_xlsx_sheets_spec(raw: Any) -> list[dict[str, Any]]:
        """Normalize flexible JSON/inline sheet specifications into [{name, rows}]."""
        def _rows_from_seq(seq: list[Any]) -> list[list[Any]]:
            if not seq:
                return []
            if isinstance(seq[0], dict):
                headers = list(seq[0].keys())
                for item in seq[1:]:
                    if isinstance(item, dict):
                        for k in item.keys():
                            if k not in headers:
                                headers.append(k)
                out = [headers]
                for item in seq:
                    if isinstance(item, dict):
                        out.append([item.get(h) for h in headers])
                return out
            if isinstance(seq[0], (list, tuple)):
                return [list(r) for r in seq]
            return [[x] for x in seq]

        if isinstance(raw, dict):
            if isinstance(raw.get("sheets"), list):
                raw = raw["sheets"]
            elif "rows" in raw:
                raw = [raw]
            else:
                specs = []
                for sname, srows in raw.items():
                    if isinstance(srows, list):
                        specs.append({"name": str(sname), "rows": _rows_from_seq(srows)})
                    elif isinstance(srows, dict) and isinstance(srows.get("rows"), list):
                        rlist = _rows_from_seq(srows["rows"])
                        if isinstance(srows.get("headers"), list):
                            rlist = [list(srows["headers"]), *rlist]
                        specs.append({"name": str(sname), "rows": rlist})
                if specs:
                    return specs
                raise ValueError("Unsupported JSON object shape for write_xlsx.")

        if isinstance(raw, list):
            if raw and isinstance(raw[0], dict) and ("rows" in raw[0] or "headers" in raw[0]):
                specs = []
                for idx, item in enumerate(raw, start=1):
                    rlist = _rows_from_seq(list(item.get("rows") or []))
                    if isinstance(item.get("headers"), list):
                        rlist = [list(item["headers"]), *rlist]
                    specs.append({"name": str(item.get("name") or f"Sheet{idx}"), "rows": rlist})
                return specs
            return [{"name": "Sheet1", "rows": _rows_from_seq(raw)}]

        raise ValueError("write_xlsx requires `sheets` list or valid `from_json_path` data.")

    async def write_xlsx(
        self,
        target_path: str,
        from_json_path: str | None = None,
        sheets: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        dst = _validate_task_path(target_path)
        if not from_json_path and sheets is None:
            return {
                "ok": False,
                "error": "write_xlsx requires either `from_json_path` or `sheets`.",
            }
        with tempfile.TemporaryDirectory(prefix="minh_xlsx_new_") as tmpdir:
            raw_spec: Any = sheets
            if from_json_path:
                src_json = _validate_task_path(str(from_json_path))
                local_json = Path(tmpdir) / "input.json"
                await self.environment.download_file(src_json, local_json)
                raw_spec = json.loads(local_json.read_text(encoding="utf-8"))

            norm_sheets = self._normalize_xlsx_sheets_spec(raw_spec)
            if not norm_sheets:
                return {"ok": False, "error": "No sheets provided to write_xlsx."}

            wb = openpyxl.Workbook()
            total_rows = 0
            try:
                for idx, sspec in enumerate(norm_sheets):
                    title = str(sspec.get("name") or f"Sheet{idx + 1}")[:31]
                    if idx == 0:
                        ws = wb.active
                        ws.title = title
                    else:
                        ws = wb.create_sheet(title=title)
                    for row in sspec.get("rows") or []:
                        clean_row: list[Any] = []
                        for val in row:
                            if isinstance(val, (dict, list)):
                                clean_row.append(json.dumps(val, ensure_ascii=False))
                            else:
                                clean_row.append(val)
                        ws.append(clean_row)
                        total_rows += 1
                local_dst = Path(tmpdir) / "created.xlsx"
                wb.save(local_dst)
            finally:
                wb.close()

            parent = posixpath.dirname(dst)
            if parent and parent != "/":
                mk = await self.environment.exec(
                    f"mkdir -p {shlex.quote(parent)}", timeout_sec=15
                )
                if mk.return_code != 0:
                    return {
                        "ok": False,
                        "error": f"Failed to create directory {parent}: {mk.stderr or mk.stdout}",
                    }
            await self.environment.upload_file(local_dst, dst)

        return {
            "ok": True,
            "target_path": dst,
            "sheet_names": [str(s.get("name") or f"Sheet{i+1}")[:31] for i, s in enumerate(norm_sheets)],
            "rows_written": total_rows,
        }

    async def update_xlsx_cells(
        self,
        source_path: str,
        target_path: str,
        updates: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        src = _validate_task_path(source_path)
        dst = _validate_task_path(target_path)
        if not isinstance(updates, dict) or not updates:
            return {
                "ok": False,
                "error": "updates must be a non-empty {sheet: {cell: value}} dict",
            }

        with tempfile.TemporaryDirectory(prefix="minh_xlsx_edit_") as tmpdir:
            local_src = Path(tmpdir) / "source.xlsx"
            local_dst = Path(tmpdir) / "output.xlsx"
            await self.environment.download_file(src, local_src)

            wb = openpyxl.load_workbook(local_src, data_only=False)
            updated_count = 0
            try:
                for sheet_name, cell_map in updates.items():
                    if sheet_name not in wb.sheetnames:
                        return {
                            "ok": False,
                            "error": (
                                f"Sheet {sheet_name!r} does not exist in {src}. "
                                f"Existing sheets: {wb.sheetnames}. Do not add sheets unless instructed."
                            ),
                        }
                    if not isinstance(cell_map, dict):
                        return {
                            "ok": False,
                            "error": f"Cell map for sheet {sheet_name!r} must be an object",
                        }
                    ws = wb[sheet_name]
                    for coord, value in cell_map.items():
                        ws[coord] = None if value == "" else value
                        updated_count += 1
                wb.save(local_dst)
            finally:
                wb.close()

            parent = posixpath.dirname(dst)
            if parent and parent != "/":
                mk = await self.environment.exec(
                    f"mkdir -p {shlex.quote(parent)}", timeout_sec=15
                )
                if mk.return_code != 0:
                    return {
                        "ok": False,
                        "error": f"Failed to create directory {parent}: {mk.stderr or mk.stdout}",
                    }
            await self.environment.upload_file(local_dst, dst)

        return {
            "ok": True,
            "source_path": src,
            "target_path": dst,
            "cells_updated": updated_count,
        }

    async def read_pdf(
        self,
        path: str,
        pages: list[int] | None = None,
        render_images: bool = False,
    ) -> dict[str, Any]:
        target = _validate_task_path(path)
        with tempfile.TemporaryDirectory(prefix="minh_pdf_") as tmpdir:
            local = Path(tmpdir) / "doc.pdf"
            await self.environment.download_file(target, local)

            reader = pypdf.PdfReader(str(local))
            total_pages = len(reader.pages)
            selected = (
                [p for p in pages if 1 <= int(p) <= total_pages]
                if pages
                else list(range(1, total_pages + 1))
            )
            page_texts: dict[str, str] = {}
            total_chars = 0
            for p_num in selected:
                txt = (reader.pages[p_num - 1].extract_text() or "").strip()
                page_texts[str(p_num)] = txt
                total_chars += len(txt)

            # Auto-render if requested OR if PDF appears scanned (very little extractable text)
            should_render = render_images or (total_pages > 0 and total_chars < 30 * len(selected))
            attachments: list[dict[str, Any]] = []
            rendered_pages: list[int] = []
            if should_render and selected:
                pdf_doc = pdfium.PdfDocument(str(local))
                try:
                    for p_num in selected[:MAX_PDF_RENDER_PAGES]:
                        page = pdf_doc[p_num - 1]
                        bitmap = page.render(scale=2.0)
                        pil_img = bitmap.to_pil()
                        data_url, w, h = _encode_pil_image(pil_img, max_dim=1600)
                        attachments.append(
                            {
                                "label": f"{target} page {p_num}/{total_pages} ({w}x{h})",
                                "data_url": data_url,
                            }
                        )
                        rendered_pages.append(p_num)
                finally:
                    pdf_doc.close()

        result: dict[str, Any] = {
            "ok": True,
            "path": target,
            "total_pages": total_pages,
            "pages_read": selected,
            "text_by_page": page_texts,
            "policy_audit_reminder": (
                "Verify EVERY sentence of EVERY article in this PDF before writing final outputs — "
                "including cross-period cutoff/carryover clauses (e.g. late refunds from earlier periods "
                "created after their close date that roll into the creation month), excluded statuses/tiers, "
                "promotional zero-price items, tie-breakers, and exact rounding rules."
            ),
        }
        if attachments:
            result["rendered_image_pages"] = rendered_pages
            result["_image_attachments"] = attachments
        return result

    async def inspect_image(self, path: str, max_dim: int = 1600) -> dict[str, Any]:
        target = _validate_task_path(path)
        bounded_dim = max(400, min(max_dim, 2400))
        with tempfile.TemporaryDirectory(prefix="minh_img_") as tmpdir:
            local = Path(tmpdir) / "image"
            await self.environment.download_file(target, local)
            with Image.open(local) as img:
                orig_w, orig_h = img.size
                fmt = img.format or "UNKNOWN"
                data_url, w, h = _encode_pil_image(img, max_dim=bounded_dim)

        return {
            "ok": True,
            "path": target,
            "original_size": [orig_w, orig_h],
            "sent_size": [w, h],
            "format": fmt,
            "note": "Image attached in the next user message for visual inspection.",
            "_image_attachments": [
                {"label": f"Image {target} ({w}x{h})", "data_url": data_url}
            ],
        }

    async def web_request(
        self,
        *,
        url: str,
        method: str = "GET",
        cookie_file: str = "/app/.session",
        params: dict[str, Any] | None = None,
        form_data: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        save_to: str | None = None,
        save_tables_json: str | None = None,
        timeout_sec: int = 30,
    ) -> dict[str, Any]:
        cleaned_url = url.strip()
        if not (cleaned_url.startswith("http://") or cleaned_url.startswith("https://")):
            return {"ok": False, "error": f"Invalid URL: {url!r}"}
        upper_method = method.strip().upper()
        bounded_timeout = max(1, min(timeout_sec, 60))

        safe_cookie = ""
        if cookie_file and cookie_file.strip():
            safe_cookie = _validate_task_path(cookie_file)

        safe_save_to = None
        if save_to and str(save_to).strip():
            safe_save_to = _validate_task_path(str(save_to))

        safe_save_tables = None
        if save_tables_json and str(save_tables_json).strip():
            safe_save_tables = _validate_task_path(str(save_tables_json))
            if safe_save_tables.startswith("/app/files/") or safe_save_tables.startswith("/app/du_lieu_cu/"):
                return {
                    "ok": False,
                    "error": f"save_tables_json must not write into protected input directories: {safe_save_tables}",
                }

        req_cfg = {
            "url": cleaned_url,
            "method": upper_method,
            "cookie_file": safe_cookie or None,
            "params": params,
            "form_data": form_data,
            "json_body": json_body,
            "headers": headers,
            "save_to": safe_save_to,
            "save_tables_json": safe_save_tables,
            "timeout_sec": bounded_timeout,
        }
        payload_b64 = base64.b64encode(
            json.dumps(req_cfg, ensure_ascii=False).encode("utf-8")
        ).decode("ascii")
        script_b64 = base64.b64encode(_WEB_HELPER_SCRIPT.encode("utf-8")).decode("ascii")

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
        res = await self.environment.exec(cmd, timeout_sec=bounded_timeout + 10)
        raw_out = (res.stdout or "").strip()
        try:
            parsed = json.loads(raw_out)
        except Exception:
            parsed = {
                "ok": False,
                "error": f"Web helper failed (rc={res.return_code}): {_truncate(raw_out + ' ' + (res.stderr or ''), 2000)}",
                "uncertain_outcome": upper_method in _MUTATING_HTTP_METHODS,
            }

        if isinstance(parsed.get("body"), str):
            has_extracted_tables = bool(
                parsed.get("tables_saved_to")
                and any(t.get("row_count", 0) > 0 for t in (parsed.get("tables_summary") or []))
            )
            body_cap = 2000 if has_extracted_tables else (MAX_OUTPUT_CHARS - 2000)
            parsed["body"] = _truncate(_strip_html_noise(parsed["body"]), body_cap)

        if not parsed.get("ok") and upper_method in _MUTATING_HTTP_METHODS:
            parsed["idempotency_warning"] = (
                f"{upper_method} request failed or timed out; outcome may be uncertain. "
                "Re-read current application state with GET before retrying to avoid duplicates."
            )
        return parsed

    async def run_command(
        self, command: str, cwd: str = "/app", timeout_sec: int = 60
    ) -> dict[str, Any]:
        target_cwd = _validate_task_path(cwd)
        bounded_timeout = max(1, min(timeout_sec, MAX_CMD_TIMEOUT_SEC))
        res = await self.environment.exec(
            command, cwd=target_cwd, timeout_sec=bounded_timeout
        )
        return {
            "ok": res.return_code == 0,
            "return_code": res.return_code,
            "stdout": _truncate(res.stdout or ""),
            "stderr": _truncate(res.stderr or ""),
        }


def format_tool_result(result: dict[str, Any]) -> str:
    """Serialize tool output compactly for model consumption (excluding binary blobs)."""
    sanitized = {k: v for k, v in result.items() if k != "_image_attachments"}
    return _truncate(json.dumps(sanitized, ensure_ascii=False, default=str))
