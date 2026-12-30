# Báo cáo tiến độ Examples & Public — Vòng 1 (Test the Limit)

Cập nhật: 2026-12-30 (**6/6 Examples đạt `Reward 1.000`**, **5/5 nhánh Public đại diện đã tự kiểm theo instruction**)

## 1. Checkpoint 6/6 Examples (API thật + Docker verifier)

| Task | Đợt mới nhất | Reward (`p / f / g`) | Tổng trial / Agent exec | Tokens (in / out) | Đường dẫn job | Trạng thái |
|---|---|---:|---:|---:|---|---|
| `d1.tra-cuu-doanh-so.s0001` | Đợt 5 | **`1.000`** (`1.0 / 1 / 1`) | `468.0s` (7m48s) / `402.0s` | `292,282` / `14,541` | `work/kit/jobs/2026-12-30__14-34-16` | **Đạt `1.000`** (`v-swift` + `v-pro` `low`), không exception, ATIF-v1.8 hợp lệ |
| `d5.xep-lich-phong-van.s0001` | Đợt 3 | **`1.000`** (`1.0 / 1 / 1`) | `321.7s` (5m22s) / `251.4s` | `246,919` / `12,112` | `work/kit/jobs/2026-12-30__10-08-03` | **Đạt `1.000`**, không exception |
| `d2.tra-nhieu-ma.s0004` | Đợt 3 | **`1.000`** (`1.0 / 1 / 1`) | `79.8s` / `27.6s` | `21,060` / `1,994` | `work/kit/jobs/2026-12-30__09-54-26` | **Đạt `1.000`**, không exception |
| `d3.chuyen-du-lieu-cu.s0004` | Đợt 2 | **`1.000`** (`1.0 / 1 / 1`) | `267.8s` (4m28s) / `207.3s` | `222,393` / `18,901` | `work/kit/jobs/2026-12-30__09-49-50` | **Đạt `1.000`**, không exception |
| `d4.tong-tien-hoa-don.s0008` | Đợt 1 | **`1.000`** (`1.0 / 1 / 1`) | `65.0s` / `12.7s` | `15,623` / `682` | `work/kit/jobs/2026-12-30__08-52-28` | **Đạt `1.000`**, không exception |
| `d6.huy-doi-don.s0002` | Đợt 2 | **`1.000`** (`1.0 / 1 / 1`) | `205.4s` / `140.7s` | `159,470` / `3,345` | `work/kit/jobs/2026-12-30__09-55-55` | **Đạt `1.000`**, không exception |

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
| GUI Desktop API | `tasks/public/d1.duyet-phieu-chi-gui.s0104` | **Đã tự kiểm theo instruction** — hoàn thành trong 28 bước (`finish_task`), đọc đủ quy chế PDF Điều 1–5, lọc danh sách `Phòng Kinh doanh` (6 dòng, 1/1 trang), từ chối `PC-4441` (`VUOT_HAN_MUC`), duyệt `PC-4442`, giữ nguyên `PC-4440` (`Phòng Kỹ thuật`, ngoài phạm vi), và xuất `/app/output/answer.json` khớp 100% ảnh màn hình | `work/kit/jobs/gui-fix-validation-04` | `293,041` in / `8,776` out (`v-pro`), `answer.json` = `{"da_duyet": ["PC-4442"], "tu_choi": {"PC-4441": "VUOT_HAN_MUC"}, "tong_tien_duyet": 13000000}`, ảnh cuối (`fff950d3...png`) xác nhận trạng thái đã lưu, 100% Desktop API |
| File/XLSX (họ khác examples) | `tasks/public/d2.bang-cong-luong.s0100` | **Lượt 2: đã tự kiểm theo instruction** — tạo `/app/output/bang_luong.xlsx` qua `inspect_xlsx(export_json_path=...)` + `write_xlsx` ở bước 16 (`12` nhân viên × `6` cột = `72/72` ô khớp tuyệt đối quy chế lương & làm tròn, giữ nguyên kiểu `int` và `cham_cong.xlsx`). Agent tiếp tục tự kiểm lại đến bước 21 nên chạm deadline nội bộ 520s một cách an toàn (`budget_exhausted`, không exception); đã nâng `inspect_xlsx.max_cols` mặc định `30 -> 60` để bảng chấm công 31 ngày không bị khuất cột cuối ở lượt đọc đầu. | `work/kit/jobs/2026-12-30__13-38-18` | `476,792` in / `17,132` out (`v-swift`), `bang_luong.xlsx` kiểm độc lập khớp 72/72 ô (`0` lệch), `0` lộ secret |
| Ảnh viết tay (họ khác examples) | `tasks/public/d4.hoa-don-viet-tay.s0100` | **Đã tự kiểm theo instruction** — hoàn thành sạch trong 6 bước (`34.5s` agent exec, 59s job), đọc 2 ảnh phiếu thu viết tay, xuất `/app/output/phieu_thu.csv` khớp 100% chữ số & chữ viết tay có dấu | `work/kit/jobs/2026-12-30__13-24-10` | `34,135` in / `1,231` out (`v-swift`), `phieu_thu.csv` có đủ 2 dòng `0481` (`1970000`, giữ số `0` đầu) và `0480` (`110000`) |
| Web nghiệp vụ (họ khác examples) | `tasks/public/d1.cap-nhat-gia-hang-loat.s0100` | **Đã tự kiểm theo instruction** — hoàn thành sạch trong 15 bước (`203.4s` agent exec, 3m58s job), đọc quy chế PDF, cập nhật đúng 4 mặt hàng `SP576752`, `SP305918`, `SP341101`, `SP424858`, kiểm lại bằng GET và ghi `/app/output/answer.json` | `work/kit/jobs/2026-12-30__13-25-17` | `220,860` in / `3,151` out (`v-swift`), `out/db_diff.jsonl` ghi đúng 4 `products` update + 4 `audit_log`, `quy_che_dinh_gia_ban.pdf` nguyên vẹn |
