"""Bounded, content-addressed visual evidence; never persist request text/headers."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
from time import time
from typing import Any

from PIL import Image


class VisionAudit:
    def __init__(self, directory: Path, max_images: int | None = None) -> None:
        self.directory = directory / 'vision'
        self.directory.mkdir(parents=True, exist_ok=True)
        if max_images is None:
            max_images = int(os.environ.get('MINH_HARNESS_VISION_MAX_IMAGES', '3'))
        self.max_images = max(0, int(max_images))
        self.step = 0
        self.request_index = 0
        self.sources: dict[str, dict[str, Any]] = {}
        self.saved: set[str] = set()

    def _image(self, url: str, *, save: bool) -> dict[str, Any]:
        if not url.startswith('data:image/') or ';base64,' not in url:
            return {'error': 'unsupported image encoding'}
        raw = base64.b64decode(url.split(',', 1)[1], validate=True)
        digest = hashlib.sha256(raw).hexdigest()
        with Image.open(io.BytesIO(raw)) as img:
            size = list(img.size)
            fmt = img.format.lower()
        path = self.directory / f'{digest}.{fmt}'
        if save and digest not in self.saved and len(self.saved) < self.max_images:
            path.write_bytes(raw)
            self.saved.add(digest)
        return {'sha256': digest, 'size': size, 'bytes': len(raw),
                'file': path.name if digest in self.saved else None}

    def _write(self, event: dict[str, Any]) -> None:
        with (self.directory / 'events.jsonl').open('a') as out:
            out.write(json.dumps({'time': time(), **event}) + '\n')

    def observation(self, step: int, call_id: str, tool: str, result: dict[str, Any]) -> None:
        for attachment in result.get('_image_attachments', []):
            item = self._image(attachment['data_url'], save=True)
            source = {'step': step, 'call_id': call_id, 'tool': tool}
            self.sources[item['sha256']] = source
            self._write({'event': 'observation', **source, **item,
                         **{key: result[key] for key in ('screen_hash', 'screen_size', 'sent_size',
                            'crop_box', 'draw_grid', 'screen_changed') if key in result}})

    def request(self, payload: dict[str, Any], attempt: int) -> None:
        """Called immediately before HTTP post, after all context reductions."""
        images = []
        text_chars = 0
        for index, msg in enumerate(payload['messages']):
            content = msg.get('content')
            if isinstance(content, str):
                text_chars += len(content)
            elif isinstance(content, list):
                for part in content:
                    if part.get('type') == 'image_url':
                        item = self._image(part['image_url']['url'], save=False)
                        images.append({**item, 'message_index': index,
                                       'source': self.sources.get(item.get('sha256'))})
                    elif part.get('type') == 'text':
                        text_chars += len(part.get('text', ''))
        self.request_index += 1
        self._write({'event': 'request', 'step': self.step, 'request_index': self.request_index,
                     'attempt': attempt, 'model': payload['model'], 'images': images,
                     'image_count': len(images), 'text_chars': text_chars,
                     'message_count': len(payload['messages'])})
