"""Bounded Probe 1: Read policy document start-to-end via screen and return to list.

Does NOT approve/reject any voucher and does NOT write /app/output/answer.json.
Separates probe_completed / probe_incomplete from full business task completion.
"""

import asyncio
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from harbor.models.agent.context import AgentContext
from minh_harness.agent import MinhAgent
from probe import Environment, ROOT


async def run() -> None:
    load_dotenv(Path("/home/dmin/Agentix/work/kit/.env.team"))
    out_dir = ROOT / "probe-policy"
    out_dir.mkdir(parents=True, exist_ok=True)
    agent = MinhAgent(
        logs_dir=out_dir,
        model_name="openai/vnptai-hackathon-2026/v-swift",
        max_steps=12,
        deadline_sec=180,
        run_mode="probe_policy",
        base_url=os.environ["VNPTAI_BASE_URL"],
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
    )
    ctx = AgentContext()
    env = Environment()
    await agent.setup(env)
    await agent.run(
        """PROBE ĐỌC QUY CHẾ CÓ GIỚI HẠN (KHÔNG xử lý phiếu chi, KHÔNG ghi /app/output/answer.json).
Môi trường desktop ảo tại http://gui.local:8000, token ở /app/.gui_token.

Mục tiêu duy nhất của probe này:
1. Chụp màn hình hiện tại. Mở liên kết quy chế duyệt phiếu chi (nếu chưa mở).
2. Đọc quy chế TỪ ĐẦU ĐẾN CUỐI bằng thao tác cuộn nhỏ (dy=1 hoặc 2; dương=xuống, âm=lên).
   Lưu ý: PDF 1/1 trang vẫn có thể bị khuất đầu hoặc cuối khi phóng to/cuộn — phải nhìn thấy rõ cả phần đầu tài liệu (`start_of_document=true`) lẫn phần cuối tài liệu (`end_of_document=true`).
3. Cập nhật `gui_progress` với `policy_sections` (mỗi mục/điều khoản gắn đúng `screen_hash` của screenshot đã thấy mục đó), `policy_notes` tóm tắt ngắn gọn các quy tắc ra quyết định, và chỉ đặt `policy_read=true` khi không còn phần nào bị thiếu/khuất.
4. Quay lại tab danh sách phiếu chi, chụp xác nhận đã thấy danh sách, rồi gọi `finish_task`.
KHÔNG duyệt/từ chối bất kỳ phiếu nào và KHÔNG tạo answer.json.""",
        env,
        ctx,
    )
    summary = {
        "metadata": ctx.metadata,
        "n_input_tokens": ctx.n_input_tokens,
        "n_output_tokens": ctx.n_output_tokens,
        "gui_progress_file": str(out_dir / "gui_progress.json"),
        "trajectory_file": str(out_dir / "trajectory.json"),
        "vision_events_file": str(out_dir / "vision" / "events.jsonl"),
    }
    (out_dir / "probe_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(run())
