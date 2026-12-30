"""Bounded Probe 2: Process exactly ONE in-scope voucher on test desktop environment.

Run ONLY after `run_probe_policy.py` passes (`termination_status == 'probe_completed'`).
This is a single-record test, NOT full task completion, and does NOT write answer.json.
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
    out_dir = ROOT / "probe-one-record"
    out_dir.mkdir(parents=True, exist_ok=True)
    agent = MinhAgent(
        logs_dir=out_dir,
        model_name="openai/vnptai-hackathon-2026/v-swift",
        max_steps=18,
        deadline_sec=240,
        run_mode="probe_single_record",
        base_url=os.environ["VNPTAI_BASE_URL"],
        model_api_key_name="VNPTAI_API_KEY",
        model_api_format="openai_chat_completions",
    )
    ctx = AgentContext()
    env = Environment()
    await agent.setup(env)
    await agent.run(
        """KIỂM THỬ XỬ LÝ ĐÚNG MỘT PHIẾU (KHÔNG chạy toàn bộ danh sách, KHÔNG ghi /app/output/answer.json).
Môi trường desktop ảo tại http://gui.local:8000, token ở /app/.gui_token.

1. Đọc đủ quy chế duyệt phiếu chi từ đầu đến cuối (gắn từng điều khoản vào `policy_sections` kèm `screen_hash`, xác nhận `start_of_document=true` và `end_of_document=true`), sau đó quay lại tab danh sách.
2. Chọn ĐÚNG MỘT phiếu chi đang chờ duyệt thuộc **Phòng Kinh doanh**.
3. Mở chi tiết phiếu và xem kỹ ảnh chứng từ (dùng `crop_box` phóng to vùng con dấu/chữ ký/số tiền nếu cần).
4. Đối chiếu từng điều khoản trong quy chế đã đọc, thực hiện duyệt hoặc từ chối (đúng mã lý do) trên giao diện, chụp lại ảnh màn hình xác nhận trạng thái đã lưu.
5. Ghi mã phiếu vừa xác nhận lưu vào `gui_progress.processed_records` rồi gọi `finish_task` ngay. Không xử lý phiếu thứ hai.""",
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
