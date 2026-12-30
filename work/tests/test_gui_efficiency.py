from minh_harness.agent import GUI_SYSTEM_PROMPT, SYSTEM_PROMPT, _detect_gui_mode

def test_gui_prompt_is_focused_and_preserves_safety():
    assert len(GUI_SYSTEM_PROMPT) < len(SYSTEM_PROMPT) * 0.65
    for required in ("screenshots", "confirmation", "saved", "policy", "out-of-scope", "Never read DOM"):
        assert required in GUI_SYSTEM_PROMPT
    assert "Do NOT use browser Find" in GUI_SYSTEM_PROMPT
    assert _detect_gui_mode("http://gui.local:8000") == "desktop"
    assert _detect_gui_mode("DISPLAY=:99") == "x11"
    assert _detect_gui_mode("read workbook") == "none"


def test_desktop_normalizes_x11_navigation_keys():
    from minh_harness.tools.gui_desktop import DesktopApiGuiAdapter
    adapter = DesktopApiGuiAdapter(None)
    assert adapter._build_payload(action="key", key="Next")["keys"] == ["pagedown"]
    assert adapter._build_payload(action="key", keys=["Prior"])["keys"] == ["pageup"]
    assert adapter._build_payload(action="key", keys=["Control_L", "End"])["keys"] == ["ctrl", "end"]

import pytest

@pytest.mark.asyncio
async def test_sequence_validates_all_actions_and_stops_on_error():
    from minh_harness.tools.env_tools import TaskEnvironmentTools
    tools = TaskEnvironmentTools(None, gui_mode='desktop')
    calls = []
    async def action(**kw):
        calls.append(kw)
        return {'ok': len(calls) != 2, 'screen_hash': 'final'}
    tools.desktop.action = action
    result = await tools.execute('desktop_sequence', {'actions': [{'action':'click','x':1,'y':2}, {'action':'type'}], 'screen_observation':'visible form'})
    assert not result['ok'] and calls == []
    result = await tools.execute('desktop_sequence', {'actions': [{'action':'click','x':1,'y':2}, {'action':'type','text':'test'}, {'action':'key','keys':['enter']}], 'screen_observation':'visible form'})
    assert not result['ok'] and len(calls) == 2 and result['failed_index'] == 1

@pytest.mark.asyncio
async def test_sequence_captures_last_and_obeys_deadline():
    from minh_harness.tools.env_tools import TaskEnvironmentTools
    tools = TaskEnvironmentTools(None, gui_mode='desktop')
    calls = []
    async def action(**kw):
        calls.append(kw)
        return {'ok': True, '_image_attachments': ['final'] if kw['capture_after'] else []}
    tools.desktop.action = action
    args = {'actions':[{'action':'key','keys':['ctrl','-']}, {'action':'key','keys':['ctrl','-']}], 'screen_observation':'PDF'}
    result = await tools.execute('desktop_sequence', args, remaining_sec=0)
    assert not result['ok'] and not calls
    result = await tools.execute('desktop_sequence', args, remaining_sec=10)
    assert result['ok'] and result['_image_attachments'] == ['final']
    assert [c['capture_after'] for c in calls] == [False, True]


def test_progress_compaction_preserves_visual_memory_and_live_snapshot():
    import json
    from minh_harness.agent import _compact_gui_progress_history
    snapshot = {"role":"user","content":"Policy exact facts and verified record state"}
    messages = [snapshot]
    for i in range(6):
        messages.extend([
            {"role":"assistant","tool_calls":[{"id":str(i),"function":{"name":"desktop_action","arguments":json.dumps({"action":"click","screen_observation":f"observed fact {i}","gui_progress":{"policy":{"notes":"long policy"}}})}}]},
            {"role":"tool","tool_call_id":str(i),"content":json.dumps({"ok":True,"screen_hash":str(i),"progress_check":{"old":"state"}})}
        ])
    _compact_gui_progress_history(messages)
    assert messages[0] is snapshot
    assert "Policy exact facts" in snapshot['content']
    for i in range(6):
        args=json.loads(messages[1+i*2]['tool_calls'][0]['function']['arguments'])
        assert args['screen_observation']==f"observed fact {i}" and args['action']=='click'
        assert ('gui_progress' in args)==(i>=4)
        assert json.loads(messages[2+i*2]['content'])['screen_hash']==str(i)
