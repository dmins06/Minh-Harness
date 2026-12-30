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

## Giới hạn hiện tại

- Đã hỗ trợ đủ 4 nhánh: **File / XLSX / CSV / JSON**, **PDF text & render ảnh** (`pypdf`, `pypdfium2`), **Web nội bộ** (`web_request` đọc cookie kín, tải file nhị phân `save_to`, không tự retry thao tác ghi), **GUI X11** (`x11_screenshot`, `x11_action` hỗ trợ tiếng Việt UTF-8, crop phóng to, lưới tọa độ), và **GUI Desktop API** (`desktop_screenshot`, `desktop_action` dùng schema live đã xác minh, giữ `/app/.gui_token` kín, quản lý trạng thái 3 miền độc lập `policy` / `list_survey` / `record_processing`).
- Limiter vòng 1 mặc định dùng chung trong cùng tiến trình: **20 req/phút**, **200.000 token/phút** toàn key (`v-flash`: 80.000, `v-swift`: 66.700, `v-pro`: 53.300 TPM). Chạy một tiến trình với `-n 1`.
- Kết quả thực nghiệm hiện tại: 5/6 examples (`d2`, `d3`, `d4`, `d5`, `d6`) đã đạt `Reward 1.000`; GUI X11 (`d4.xem-tim-hoa-don.s0100`) đã tự kiểm theo instruction; GUI Desktop API (`d1.duyet-phieu-chi-gui.s0104`) đã vượt qua cả hai probe đọc quy chế và xử lý 1 phiếu trên Docker host.
- Example `d1.tra-cuu-doanh-so.s0001` đang chủ động tạm hoãn ở mức `0.375` (`P=0.75, G=1`, không exception) để hoàn thiện các nhánh còn lại trước. Xem chi tiết tại [work/reports/examples_progress.md](work/reports/examples_progress.md).
