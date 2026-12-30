# Điều tra job 2026-12-30__11-34-05

## Kết luận và giới hạn

Giữ nguyên max_steps=40 và model selection. Không chạy lại toàn task (0/1 lượt).
Job gốc kết thúc budget_exhausted sau 40 lượt, 342.014 input / 2.283 output token, không có answer.json.
Không có screenshot hay bản ghi request HTTP trong job gốc: không thể chứng minh hồi tố ảnh runtime đã tới model, ảnh có đúng nội dung, hay nguyên nhân chính xác của vòng lặp cũ.

Code hiện tại có đủ đường truyền ảnh, được kiểm chứng bằng HTTP MockTransport và hai probe gateway thật. Không phát hiện lỗi chỉ gửi JSON metadata trong đường này. Không dùng DOM, backend nghiệp vụ, seed, nội dung PDF/ảnh nguồn để giải GUI; chỉ xem screenshot từ Desktop API. Compose chỉ dùng dựng môi trường và credentials do adapter tự nạp.

## Bằng chứng trước

- Trajectory gốc: 1 desktop_screenshot, 25 scroll, 12 key, 1 type, 1 click; cả 40 phản hồi agent không có nội dung mô tả quan sát.
- Input mỗi lượt tăng từ 3.200 lên 12.656. Tổng 342.014 là tổng input qua 40 request, không phải kích thước context cuối.
- `v-pro` do `agent.py` mặc định ưu tiên cho Desktop API, có comment là giả thuyết khả năng định vị; cấu hình/tiêu đề v-swift không quyết định model thực. Chưa có A/B chứng minh ưu thế. Không đổi model trong điều tra.
- Code trước thay đổi giữ tối đa hai ảnh trước request; text/tool_calls vẫn tích lũy. Không đủ telemetry để tách chính xác image-token và text-token từ usage cũ. Ước lượng 1.800 token/ảnh trong limiter là heuristic, không phải số gateway đo.

## Truy vết và thay đổi

`DesktopApiGuiAdapter.action` → POST /v1/action → screenshot mới GET /v1/screenshot → download PNG → prepare_gui_image → `_image_attachments` → TaskEnvironmentTools.execute → pending_images → user message `image_url` → rút gọn lịch sử → GatewayModelClient payload `messages` → httpx POST.

- `vision_audit.py`: lưu tối đa 80 ảnh PNG khác nhau theo SHA256, tái sử dụng ảnh trùng; ghi events.jsonl cho mọi observation và mỗi lần chuẩn bị POST, gồm step/call_id, hash ảnh gửi, file, kích thước, số byte, số ảnh/request, model, số ký tự content text. Không lưu headers, URL gateway, text request, base64 hay credentials. Metadata request được ghi ngay trước POST; test kiểm chứng cả body HTTP thật của client, không chỉ đối số vào chat_completion.
- Bổ sung sent_size/crop_box/draw_grid sau desktop_action. Ảnh gốc và ảnh có grid có hash khác nhau; screen_hash là hash gốc rút gọn, sha256 của audit là bytes PNG thực sự gửi model.
- Giữ hai ảnh gần nhất; khi lỗi context giữ một ảnh mới nhất. Sửa giá trị trả về của emergency compaction để việc chỉ xóa ảnh cũ cũng cho phép retry.
- Hướng dẫn dựa trên screenshot mới: PDF mở tab mới thì trở về tab danh sách; Alt+Left chỉ dùng điều hướng cùng tab. Đợi/capture lại khi PDF đang tải. Scroll nhỏ 1–2 để đọc đoạn nối tiếp; nhận biết tổng số trang, thanh cuộn và cuối nội dung trước khi quay về danh sách.
- `gui_progress` tùy chọn trên GUI tools/finish_task: current_page, policy_read/notes, viewed_records, processed_records, remaining, end_of_document, next_action; chỉ nhận update gắn với hash screenshot gần nhất; giữ bản mới nhất ngoài vùng compact tool outputs. Đây là khai báo của model, không phải verifier. Chặn chuyển policy_read sang true khi không khai báo đã quan sát cuối tài liệu. Guard này chỉ kiểm tra nhất quán, không chứng minh model đã đọc đủ.

## Quan sát trực tiếp từ phiên GUI riêng

1. Screenshot đầu 1280×720, screen_hash `8695367327d6`, trùng hash màn hình đầu job cũ. Trang danh sách hiển thị 43 dòng, trang 1/3.
2. Click liên kết quy chế mở tab thứ hai. Screenshot ngay sau action còn PDF trắng đang tải; wait 1 giây cho thấy tài liệu, chỉ báo 1/1 trang.
3. Nội dung đầu hiện Điều 1–4 và đầu Điều 5. Scroll dy=5 đi xuống vùng trắng cuối trang; dy=-3 trở lại Điều 2–5. Đây là ví dụ thực tế cho việc cuộn quá xa trong PDF một trang; không khẳng định mọi vòng lặp cũ cùng nguyên nhân.
4. Chỉ dựa vào ảnh đã thấy: quy chế có hạn mức 15 triệu, chữ ký trưởng bộ phận và thứ tự THIEU_CHU_KY → VUOT_HAN_MUC. Không dùng các dữ liệu này để tự xử lý phiếu trong probe.

## Probe model thật (mỗi probe giới hạn 4 lượt / 120 giây)

- model-probe: 3 lượt, termination_status=completed; screenshot PDF → click tab danh sách → finish. Request thực tế lần lượt chứa 0, 1, 2 ảnh. Đã xem screenshot cuối xác nhận danh sách. Usage 14.373 input / 802 output.
- model-probe2: 3 lượt, termination_status=completed; usage 14.855 input / 937 output. Kiểm tra lại sau tăng hướng dẫn grounding và cho phép cập nhật tiến độ khi finish. Cũng chỉ screenshot → click tab danh sách → finish; chi tiết trong trajectory và vision/events.jsonl.
- Cả hai dùng v-pro. Hai probe này là kiểm tra nhỏ, không chạy toàn task, không duyệt/từ chối, không tạo answer.json.
- Gate chưa đạt: probe đầu ghi sai PC-4441 ở header PDF; cả hai từng khai policy_read=true khi chỉ nhìn Điều 2–5 và end_of_document=false. Không coi lời tự báo hoàn thành này là bằng chứng đọc đầy đủ. Sau đó thêm guard nhất quán và test offline; chưa kiểm chứng guard bằng lượt model thứ ba. Vì vậy không chạy full task.

## Trạng thái nghiệp vụ và phần còn thiếu

Chưa có quyết định nghiệp vụ nào được xác nhận hoàn tất. Chưa mở/đánh giá ảnh chứng từ từng phiếu, chưa xác minh chữ ký/con dấu, chưa duyệt/từ chối, chưa xác minh toàn bộ trang/lọc danh sách, chưa có answer.json. Còn cần probe ngắn chứng minh model ghi tiến độ đúng từ nội dung ảnh (đọc từ đầu tới cuối quy chế và chuyển sang phiếu tiếp theo) trước khi dùng tối đa một lượt đầy đủ với max_steps=40.

Public không có verifier; không chấm điểm. `completed` ở trên chỉ là kết thúc của yêu cầu kiểm tra điều hướng, không phải kết quả task gốc.

## Kiểm thử

`tests.txt`: 29 passed trước guard cuối. `tests-final.txt`: 12 passed, 17 deselected trên phiên bản cuối, bao gồm GUI/compaction/progress.
MockTransport không gọi API: kiểm tra ảnh mới đi từ tool result qua agent tới body HTTP; giữ 2 ảnh / giữ ảnh mới nhất khi compact khẩn cấp; audit không lưu auth/base64; giới hạn/lưu trùng ảnh; từ chối progress sai hash; không chấp nhận policy_read mới khi chưa có end_of_document.

## Chỉ mục ảnh đã quan sát

- [manual step 1 — 8695367327d6](vision/70e2b88e912febc235ac1e86dc1650c1e9d637ebe1fdf283b2407cae13018b92.png)
- [manual step 2 — 716f4850a3d9](vision/95e9e287b9deb39915a706e4580dce173b830ed1c8dc8c3fe992eb7c235ed480.png)
- [manual step 3 — b0ad1155764d](vision/613fe4f7b9a9ce471d836bb9f71acbf3496edf434a13172e7faf56774d899a6b.png)
- [manual step 4 — 0490558dd73b](vision/9552f0112180d338b9e80ceab6ab5d35b18d39b6f3263c631ff890e5ee3a3a33.png)
- [manual step 5 — 8e4a024a7e0d](vision/80667a5111baf0222849bdb82b84ae9c1154c37358df132f0dce20502b2cc144.png)
- [manual step 6 — f6d395cac31a](vision/86047107e2d882d3c754c1260179c68476b2fd967a3217d2d664d217f1192e1f.png)
- [model-probe step 1 — 8e4a024a7e0d](model-probe/vision/80667a5111baf0222849bdb82b84ae9c1154c37358df132f0dce20502b2cc144.png)
- [model-probe step 2 — aa6d2dba2031](model-probe/vision/e7384c36840fc4f2044673ce1cf1589eb626a6485ddece590edcfd51d3931c38.png)
- [model-probe2 step 1 — f6d395cac31a](model-probe2/vision/86047107e2d882d3c754c1260179c68476b2fd967a3217d2d664d217f1192e1f.png)
- [model-probe2 step 2 — 3e8527d144b7](model-probe2/vision/d039d9285bdb72516197530e2e5e9c4c1395f795b3eeadb52aadb29ac8cd6c6d.png)
