# Agentix — VNPT AI Hackathon 2026 Track 2 Harness

Workspace triển khai harness Track 2 cho Minh trên nền Harbor `0.27.0`, định hướng tương thích đóng gói vòng 2.

## Cấu trúc thư mục

- `submission/`: Mã nguồn và tệp đóng gói nộp vòng 2 (sạch, không chứa kit, gold, solution, `.env`, hay secret).
  - `submission.json`: Khai báo `minh_harness.agent:MinhAgent`.
  - `Dockerfile`: `linux/amd64`, Python `3.12-slim-bookworm`, `harbor==0.27.0`, `WORKDIR /harness`, không `VOLUME`, chạy được với uid `65534` và root filesystem read-only.
  - `requirements.txt`: Dependencies đã pin cho chạy offline.
  - `README.md`: Hướng dẫn build, kiểm import vòng 2 và chạy qua `track2`.
  - `minh_harness/`: Gói Python gồm `agent.py`, `models.py`, `gui_state.py`, `trajectory.py`, `verify.py`, `vision_audit.py`, và `tools/` (`env_tools.py`, `gui_x11.py`, `gui_desktop.py`).
- `work/`: Môi trường ảo Python 3.12 (`work/.venv`, không commit), bộ kiểm thử (`work/tests/`), và báo cáo tiến độ (`work/reports/examples_progress.md`).
- `extracted/kit/`: Bộ starter kit tham chiếu (giữ nguyên, không chỉnh sửa, không commit).

## Chạy kiểm thử local

```bash
PYTHONDONTWRITEBYTECODE=1 LITELLM_LOCAL_MODEL_COST_MAP=True \
  PYTHONPATH=/home/dmin/Agentix/submission \
  /home/dmin/Agentix/work/.venv/bin/pytest -v /home/dmin/Agentix/work/tests/test_minh_harness.py
```

## Chạy kiểm thử container vòng 2 và example thực tế (cần Docker + `.env.team`)

1. Kiểm import container vòng 2 (từ `submission/`): xem lệnh trong [submission/README.md](submission/README.md).
2. Sao chép `extracted/kit/` sang `work/kit/`, tạo `work/kit/.env.team` với `VNPTAI_API_KEY`, `VNPTAI_BASE_URL`, `VNPTAI_MODELS`, cài `track2` vào `work/.venv`, rồi chạy:

```bash
cd /home/dmin/Agentix/work/kit
/home/dmin/Agentix/work/.venv/bin/track2 doctor
/home/dmin/Agentix/work/.venv/bin/track2 run -p tasks/examples/d2.tra-nhieu-ma.s0004 -a oracle -n 1
PYTHONPATH=/home/dmin/Agentix/submission /home/dmin/Agentix/work/.venv/bin/track2 run \
  -p tasks/examples/d2.tra-nhieu-ma.s0004 \
  --agent-import-path minh_harness.agent:MinhAgent -n 1
```

## Trạng thái thực nghiệm hiện tại

- Đã hỗ trợ đủ các nhánh:
  - **File / XLSX / CSV / JSON:** `inspect_xlsx(..., export_json_path=...)`, `update_xlsx_cells`, `write_xlsx` (bảo toàn kiểu số nguyên/thực bằng `openpyxl` phía harness).
  - **PDF text & render ảnh:** `read_pdf` (`pypdf`, `pypdfium2`), `inspect_image`.
  - **Web nội bộ:** `web_request` (đọc `/app/.session` kín, tải file nhị phân `save_to`, trích toàn bộ bảng HTML lớn ra JSON `save_tables_json`, không tự retry thao tác ghi).
  - **GUI X11:** `x11_screenshot`, `x11_action` (hỗ trợ tiếng Việt UTF-8, crop phóng to, lưới tọa độ).
  - **GUI Desktop API:** `desktop_screenshot`, `desktop_action`, `desktop_sequence` (giữ `/app/.gui_token` kín, quản lý trạng thái 3 miền độc lập `policy` / `list_survey` / `record_processing`).
- Limiter vòng 1 mặc định dùng chung trong cùng tiến trình: **20 req/phút**, **200.000 token/phút** toàn key (`v-flash`: 80.000, `v-swift`: 66.700, `v-pro`: 53.300 TPM), kết hợp chia tải 2 pha `v-swift` → `v-pro` (`reasoning_effort="low"`) cho bài có quy chế PDF. Chạy một tiến trình với `-n 1`.
- **Kết quả thực nghiệm đã xác nhận:**
  - **6/6 Examples (`d1`, `d2`, `d3`, `d4`, `d5`, `d6`) đều đã đạt `Reward 1.000`** (`F=1, G=1, P=1, Exceptions=0`).
  - **5/5 task Public đại diện** (`d4.xem-tim-hoa-don.s0100` X11, `d1.duyet-phieu-chi-gui.s0104` Desktop API, `d2.bang-cong-luong.s0100` XLSX+PDF, `d4.hoa-don-viet-tay.s0100` Ảnh viết tay, `d1.cap-nhat-gia-hang-loat.s0100` Web ERP+PDF) đều đã chạy thực tế và tự kiểm đạt theo instruction. Xem chi tiết tại [work/reports/examples_progress.md](work/reports/examples_progress.md).
