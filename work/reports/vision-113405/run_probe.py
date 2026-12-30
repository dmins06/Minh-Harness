import asyncio
import os
from pathlib import Path
from dotenv import load_dotenv
from harbor.models.agent.context import AgentContext
from minh_harness.agent import MinhAgent
from probe import Environment, ROOT

async def run():
    load_dotenv(Path('/home/dmin/Agentix/work/kit/.env.team'))
    agent = MinhAgent(logs_dir=ROOT/'model-probe2', model_name='openai/vnptai-hackathon-2026/v-swift',
        max_steps=4, deadline_sec=120, base_url=os.environ['VNPTAI_BASE_URL'], model_api_key_name='VNPTAI_API_KEY', model_api_format='openai_chat_completions')
    ctx = AgentContext()
    await agent.setup(Environment())
    await agent.run('''Kiểm tra điều hướng có giới hạn qua http://gui.local:8000, token /app/.gui_token.
Chụp màn hình hiện tại. Quay về tab danh sách phiếu chi đã mở bằng thao tác phù hợp với ảnh.
Chụp và xác nhận đã trở lại danh sách. Cập nhật gui_progress theo ảnh.
Không duyệt/từ chối, không mở phiếu khác, không viết answer.json. Kết thúc sau khi thấy danh sách.''', Environment(), ctx)
    print(ctx.metadata)
asyncio.run(run())
