# Báo cáo tiến độ Examples & Public — Vòng 1 (Test the Limit)

Cập nhật: 2026-12-30 (checkpoint `d5` đạt `1.000`, hoãn `d1`, bổ sung 2 nhánh GUI X11 & Desktop API)

## 1. Checkpoint 6 Examples (API thật `v-swift` + Docker verifier)

| Task | Đợt mới nhất | Reward (`p / f / g`) | Tổng trial / Agent exec | Tokens (in / out) | Đường dẫn job | Trạng thái |
|---|---|---:|---:|---:|---|---|
| `d5.xep-lich-phong-van.s0001` | Đợt 3 | **`1.000`** (`1.0 / 1 / 1`) | `321.7s` (5m22s) / `251.4s` | `246,919` / `12,112` | `work/kit/jobs/2026-12-30__10-08-03` | **Đạt**, không exception |
| `d1.tra-cuu-doanh-so.s0001` | Đợt 3 | `0.375` (`0.75 / 0 / 1`) | `344.5s` (5m45s) / `279.8s` | `208,062` / `21,443` | `work/kit/jobs/2026-12-30__10-13-33` | **Lỗi còn tồn tại — chủ động TẠM HOÃN** (không exception; không đánh dấu đạt; sẽ quay lại trước batch 100) |
| `d2.tra-nhieu-ma.s0004` | Đợt 3 | `1.000` (`1.0 / 1 / 1`) | `79.8s` / `27.6s` | `21,060` / `1,994` | `work/kit/jobs/2026-12-30__09-54-26` | Từng đạt `1.000` ở lượt trước (chưa kiểm lại trên bản có GUI) |
| `d3.chuyen-du-lieu-cu.s0004` | Đợt 2 | `1.000` (`1.0 / 1 / 1`) | `267.8s` (4m28s) / `207.3s` | `222,393` / `18,901` | `work/kit/jobs/2026-12-30__09-49-50` | Từng đạt `1.000` ở lượt trước (chưa kiểm lại trên bản có GUI) |
| `d4.tong-tien-hoa-don.s0008` | Đợt 1 | `1.000` (`1.0 / 1 / 1`) | `65.0s` / `12.7s` | `15,623` / `682` | `work/kit/jobs/2026-12-30__08-52-28` | Từng đạt `1.000` ở lượt trước (chưa kiểm lại trên bản có GUI) |
| `d6.huy-doi-don.s0002` | Đợt 2 | `1.000` (`1.0 / 1 / 1`) | `205.4s` / `140.7s` | `159,470` / `3,345` | `work/kit/jobs/2026-12-30__09-55-55` | Từng đạt `1.000` ở lượt trước (chưa kiểm lại trên bản có GUI) |

## 2. Hai nhánh GUI đã triển khai (chờ chạy thực tế trên host Docker)

1. **GUI X11 (`submission/minh_harness/tools/gui_x11.py`)** — mục tiêu kiểm thử: `tasks/public/d4.xem-tim-hoa-don.s0100`:
   - `x11_screenshot(crop_box, draw_grid)`: chụp `DISPLAY=:99` qua `import -window root` trong task container + `download_file`; hỗ trợ crop phóng to và lưới tọa độ 100px.
   - `x11_action(...)`: `click`, `double_click`, `right_click`, `type`, `clear_and_type`, `key`, `scroll`, `wait` qua `xdotool`; hỗ trợ gõ tiếng Việt UTF-8 qua clipboard (`xclip`/`xsel` + `ctrl+v`, fallback `xdotool type`); mặc định chụp lại ảnh màn hình sau thao tác.
2. **GUI Desktop API (`submission/minh_harness/tools/gui_desktop.py`)** — mục tiêu kiểm thử: `tasks/public/d1.duyet-phieu-chi-gui.s0104`:
   - Đọc `/app/.gui_token` kín bên trong tiến trình task, gửi `Authorization: Bearer <token>` (không in ra prompt/log; `SecretRedactor` che thêm mẫu `gui-...`).
   - `desktop_screenshot(crop_box, draw_grid)`: gọi `GET http://gui.local:8000/v1/screenshot` + tự dò schema `POST /v1/action` qua `GET http://gui.local:8000/openapi.json` trên lượt đầu thay vì đoán tên trường JSON.
   - `desktop_action(...)`: hỗ trợ đủ 7 thao tác (`click`, `double_click`, `drag`, `type`, `key`, `scroll`, `wait`) + `raw_payload` dự phòng; tự khớp tên khóa discriminator (`action` vs `type`) theo OpenAPI; mặc định chụp lại ảnh màn hình sau thao tác.
3. **Chống lặp & tuân thủ GUI (`agent.py`):**
   - Bắt buộc thao tác GUI chỉ qua ảnh màn hình/chuột/phím (cấm đọc seed/DB/DOM/backend nghiệp vụ ẩn).
   - Nâng `max_steps=40` (vẫn nằm trong `deadline_sec=520.0`), phát hiện và dừng sớm nếu lặp 4 thao tác GUI y hệt nhau liên tiếp.
   - Giữ nguyên limiter vòng 1 dùng chung toàn key (20 RPM / 200K TPM; 80K / 66.7K / 53.3K TPM theo model).

## 3. Kế hoạch kiểm thử Public đại diện (`-n 1`, không có verifier)

*Lưu ý: task public không có verifier — chỉ báo trạng thái "đã chạy và tự kiểm theo instruction" kèm bằng chứng artifact/screenshot, tuyệt đối không gán Reward 1.0.*

| Nhánh | Task đại diện | Trạng thái | Đường dẫn job | Bằng chứng tự kiểm |
|---|---|---|---|---|
| GUI X11 | `tasks/public/d4.xem-tim-hoa-don.s0100` | **Lượt 2: đã tự kiểm theo instruction** — hoàn thành sạch trong 10 bước, `agent_exec=52.1s` (giảm từ 475.9s), `57.7K` token (giảm 8×), không vòng lặp, gọi `finish_task` | `work/kit/jobs/2026-12-30__10-52-57` | `out/gui_diff.jsonl` lưu đủ 4 trường có dấu tiếng Việt, 100% qua kênh X11, không lộ secret |
| GUI Desktop API | `tasks/public/d1.duyet-phieu-chi-gui.s0104` | **Probe 1 (`probe-policy`) ĐẠT** (7 bước, đọc đủ Điều 1–5, quay lại danh sách); **Probe 2 (`probe-one-record`) xác nhận ảnh sau lưu** (`PC-4441` → `Từ chối / VUOT_HAN_MUC`); **Lượt full (`12-11-13`) chưa hoàn thành** (`budget_exhausted`, 40 bước, `db_diff.jsonl` `n=0`, chưa có `answer.json`): mở PDF và `PC-4441` trong 9 bước nhưng dao động cuộn lên/xuống trên `PC-4441` suốt S10–S41 mà không cập nhật `gui_progress` | `work/kit/jobs/2026-12-30__12-11-13` (và `work/reports/vision-113405/probe-policy/`, `probe-one-record/`) | `agent_exec=503.3s`, `408,954` in / `2,443` out (`v-pro`), `SECRET_LEAK=None`, ATIF-v1.8 hợp lệ |
| File/XLSX (họ khác examples) | `tasks/public/d2.bang-cong-luong.s0100` | Chờ sau khi 2 nhánh GUI chạy lại ổn | — | — |
| Web nghiệp vụ (họ khác examples) | `tasks/public/d1.cap-nhat-gia-hang-loat.s0100` | Chờ sau khi 2 nhánh GUI chạy lại ổn | — | — |
