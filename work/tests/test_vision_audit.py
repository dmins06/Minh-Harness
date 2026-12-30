import base64
import io
import json
from pathlib import Path

import httpx
import pytest
from PIL import Image
from harbor.models.agent.context import AgentContext
from minh_harness.agent import MinhAgent, _compact_history_on_context_limit
from minh_harness.tools.env_tools import TaskEnvironmentTools
from minh_harness.vision_audit import VisionAudit
from test_minh_harness import LocalFakeEnvironment


def picture(color):
    buf = io.BytesIO()
    Image.new('RGB', (1280, 720), color).save(buf, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


@pytest.mark.asyncio
async def test_screenshot_action_images_reach_http_after_compaction(tmp_path, monkeypatch):
    monkeypatch.setenv('VNPTAI_API_KEY', 'test-only-secret')
    monkeypatch.setenv('VNPTAI_MODELS', 'vnptai-hackathon-2026/v-pro')
    pictures = [picture(c) for c in ('red', 'green', 'blue')]
    turn = 0

    async def execute(self, name, args, **kwargs):
        return {'ok': True, 'screen_size': [1280, 720], 'sent_size': [1280, 720],
                'screen_changed': True, 'screen_hash': f'screen-{turn}',
                '_image_attachments': [{'label': 'screenshot', 'data_url': pictures[turn-1]}]}

    def handler(request):
        nonlocal turn
        body = json.loads(request.content)
        schemas = {t['function']['name']: t['function']['parameters'] for t in body['tools']}
        assert 'screen_observation' in schemas['desktop_action']['required']
        assert 'gui_progress' in schemas['finish_task']['required']

        urls = [p['image_url']['url'] for m in body['messages'] if isinstance(m.get('content'), list)
                for p in m['content'] if p.get('type') == 'image_url']
        assert urls == pictures[max(0, turn-2):turn]
        turn += 1
        # A fourth response observes the third screenshot without another capture.
        calls = [] if turn == 4 else [{'id': f'c{turn}', 'type': 'function', 'function': {
            'name': 'desktop_screenshot' if turn == 1 else 'desktop_action',
            'arguments': '{}' if turn == 1 else json.dumps({'action': 'key', 'keys': ['Tab'], 'gui_progress': {'evidence_screen_hash': 'screen-1' if turn == 2 else 'wrong-hash', 'policy_read': True, 'end_of_document': False, 'policy_notes': 'Observed partial policy' if turn == 2 else 'Unsupported replacement', 'processed_records': [], 'remaining': ['Read earlier sections']}})}}]
        return httpx.Response(200, json={'id': f'r{turn}', 'model': body['model'],
            'choices': [{'finish_reason': 'tool_calls' if calls else 'stop',
                         'message': {'role': 'assistant', 'content': '', 'tool_calls': calls}}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 1}})

    monkeypatch.setattr(TaskEnvironmentTools, 'execute', execute)
    real_client = httpx.AsyncClient
    monkeypatch.setattr('minh_harness.models.httpx.AsyncClient',
                        lambda *a, **kw: real_client(*a, transport=httpx.MockTransport(handler), **kw))
    agent = MinhAgent(logs_dir=tmp_path/'logs', max_steps=4,
        model_name='openai/vnptai-hackathon-2026/v-pro', base_url='https://test.invalid/v1',
        model_api_key_name='VNPTAI_API_KEY', model_api_format='openai_chat_completions')
    await agent.run('Desktop http://gui.local:8000', LocalFakeEnvironment(tmp_path/'env'), AgentContext())
    events = [json.loads(x) for x in (tmp_path/'logs/vision/events.jsonl').read_text().splitlines()]
    requests = [e for e in events if e['event'] == 'request']
    assert [e['image_count'] for e in requests] == [0, 1, 2, 2]
    assert requests[-1]['images'][-1]['source'] == {'step': 3, 'call_id': 'c3', 'tool': 'desktop_action'}
    assert requests[-1]['images'][-1]['size'] == [1280, 720]
    progress = json.loads((tmp_path/'logs/gui_progress.json').read_text())
    assert progress['policy_read'] is False
    assert progress['policy']['notes'] == 'Observed partial policy'
    assert progress['processed_records'] == []
    assert 'base64' not in json.dumps(events) and 'test-only-secret' not in json.dumps(events)


def test_emergency_compaction_keeps_latest_image_and_audit_deduplicates(tmp_path):
    old, new = picture('red'), picture('blue')
    messages = [{'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': u}}]} for u in (old, new)]
    assert _compact_history_on_context_limit(messages) is True
    assert messages[-1]['content'][0]['image_url']['url'] == new
    assert messages[0]['content'][0]['type'] == 'text'
    audit = VisionAudit(tmp_path, max_images=1)
    for step, url in enumerate((old, old, new)):
        audit.observation(step, f'c{step}', 'desktop_action', {'_image_attachments': [{'data_url': url}]})
    assert len(list((tmp_path/'vision').glob('*.png'))) == 1
    assert len((tmp_path/'vision/events.jsonl').read_text().splitlines()) == 3
