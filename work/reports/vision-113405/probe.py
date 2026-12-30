"""Bounded GUI-only probe; no model/API calls. Run with one JSON action argument."""
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from minh_harness.tools.gui_desktop import DesktopApiGuiAdapter
from minh_harness.vision_audit import VisionAudit

ROOT = Path(__file__).resolve().parent
class Environment:
    async def exec(self, command, **kwargs):
        p = subprocess.run(['docker', 'exec',
                            'agentix-vision-debug-main-1', 'sh', '-c', command],
                           capture_output=True, text=True, timeout=kwargs.get('timeout_sec', 30))
        return SimpleNamespace(stdout=p.stdout, stderr=p.stderr, return_code=p.returncode)

    async def download_file(self, source, target):
        subprocess.run(['docker', 'cp',
                        'agentix-vision-debug-main-1:' + source, str(target)],
                       check=True, capture_output=True)

    async def upload_file(self, source, target):
        subprocess.run(['docker', 'cp',
                        str(source), 'agentix-vision-debug-main-1:' + target],
                       check=True, capture_output=True)

async def main():
    adapter = DesktopApiGuiAdapter(Environment())
    audit = VisionAudit(ROOT)
    step = len((ROOT/'actions.jsonl').read_text().splitlines())+1 if (ROOT/'actions.jsonl').exists() else 1
    args = json.loads(sys.argv[1]) if len(sys.argv)>1 else {}
    result = await adapter.action(**args) if args else await adapter.screenshot()
    audit.observation(step, f'probe-{step}', 'desktop_action' if args else 'desktop_screenshot', result)
    with (ROOT/'actions.jsonl').open('a') as f:
        f.write(json.dumps({'step':step, 'args':args, 'ok':result.get('ok')})+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('_image_attachments','discovered_action_schema','body')}))
    print('step',step)
if __name__ == "__main__":
    asyncio.run(main())
