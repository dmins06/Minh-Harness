# Lộ trình xây harness Track 2 cho Minh

Đối chiếu ngày 30/12/2026, theo ZIP `vnptai-track2-kit-public-100.zip` và PDF Submission Guideline vòng 2, phiên bản 1.0 tháng 12/2026 do người dùng cung cấp. Đây là phân tích kỹ thuật và kế hoạch triển khai, chưa phải harness đã chạy đạt điểm.

**Kết luận:** xây một lớp agent Harbor điều khiển môi trường qua các phương thức `environment`, với bốn nhánh file / web / desktop API / X11; kiểm tra đầu ra và trạng thái ứng dụng trước khi kết thúc. Ngay từ đầu đóng gói theo giới hạn vòng 2. Không dùng `track2 submit pack` để tạo bài nộp vòng 2.

## 1. Phạm vi đã kiểm chứng

Nhãn trong tài liệu:

- **[KIT]**: đọc trực tiếp mã nguồn, cấu hình, instruction hoặc example trong ZIP.
- **[PDF]**: yêu cầu từ tài liệu vòng 2; số trang dưới đây là số in trên PDF.
- **[CHẠY]**: kiểm tra thực tế trong phiên phân tích này.
- **[ĐỀ XUẤT]**: thiết kế dành cho Minh; chưa phải hợp đồng do BTC xác nhận.
- **[CHƯA XÁC MINH]**: cần kiểm tra bằng đúng Harbor/image hoặc hỏi BTC.

Tệp `/mnt/data/vnptai-track2-kit-public-100.zip` không hiện diện trên máy phiên này. Đã lấy đúng tệp đính kèm cùng tên qua cuộc trò chuyện tham chiếu. Bản giải nén dùng để phân tích nằm ở:

```text
/home/dmin/Documents/Codex/2026-12-30/referenced-chatgpt-conversation-this-is-an/work/extracted/kit
```

Mọi đường dẫn bắt đầu `tasks/`, `track2/`, `README.md` bên dưới đều tính từ **gốc kit** này. Đường dẫn `/app/...`, `/out/...` là trong môi trường task; `/work`, `/tmp`, `self.logs_dir` thuộc môi trường harness theo cách BTC triển khai. Không đồng nhất filesystem của hai container.

[CHẠY] Đã kiểm kê 1.880 mục ZIP, phân tích 106 `task.toml`, thống kê instruction/cấu trúc môi trường của toàn bộ task, đọc các phần điều phối CLI/đóng gói/kiểm toàn vẹn, 6 example và các bộ chấm đi kèm. Đã chạy trợ giúp CLI và kiểm tra dựng tham số Harbor offline; phân tích cú pháp các file Python thành công trên Python 3.12.3. Đã trích toàn văn PDF 8 trang và kiểm tra hình trang 5–6.

[CHƯA XÁC MINH] Máy này chưa có package `harbor` và `dirhash`. Chưa chạy `doctor`, pull image, oracle, harness, gateway hay bộ chấm Docker; chưa đối chiếu lại hash thư mục theo thuật toán `dirhash`. Không có kết quả thực nghiệm 1.0 hoặc điểm public nào trong báo cáo này. Không đọc trực quan từng ảnh/từng tài liệu nghiệp vụ trong 100 task; việc đó là công việc của harness lúc giải task, không cần để xác định hợp đồng chạy.

## 2. Kit thực sự chứa gì

[KIT] `RELEASE` là `public-100`; `pyproject.toml` yêu cầu Python >=3.12, phụ thuộc `harbor==0.27.0`, đăng ký `track2 = track2.cli:main`.

| Thành phần | Vai trò đã xác minh |
|---|---|
| `README.md` | Hợp đồng harness, thao tác chạy public, hạn mức và cách nộp vòng public |
| `track2/cli.py` | Parse CLI, đọc cấu hình kết nối, dựng lệnh Harbor, doctor, batch/resume/pack |
| `track2/pack.py` | Kiểm job, dò giá trị key đã biết, manifest và ZIP kết quả public |
| `track2/integrity.py` | Kiểm checksum cả thư mục task; xử lý file rác |
| `track2/mtime.py` | Gán mtime theo nội dung để tránh Docker dùng dữ liệu cũ giữa task |
| `track2.json` | `api_format=openai_chat_completions`, `environment=docker` |
| `CHECKSUMS.json` | Hash chuẩn của task examples/public; không phải bảng đáp án |
| `IMAGES.txt` | 5 image nền ghim digest: biz-app, env-base, gui-desktop, gui-service, verifier-base |
| `tasks/public/` | 100 task, 37 họ task; không có `tests/` hay `solution/` |
| `tasks/examples/` | 6 task, mỗi task có `tests/` và `solution/` |

Phân bố public theo mã: d1=17, d2=17, d3=17, d4=16, d5=16, d6=17. Không dùng mã d1–d6 làm nhánh tương tác duy nhất: một nhóm có thể gồm cả file, web và GUI.

Phân loại theo cấu trúc môi trường, đã đối chiếu instruction:

| Kiểu | Số task public | Nhận diện và ví dụ chính xác |
|---|---:|---|
| File | 38 | `tasks/public/d2.cong-theo-thang.s0100/`; dữ liệu `/app/files`, đầu ra theo instruction |
| Web nghiệp vụ | 39 | `tasks/public/d1.cap-nhat-gia-hang-loat.s0100/`; web nội bộ + phiên đăng nhập |
| Desktop API | 11 | `tasks/public/d1.duyet-phieu-chi-gui.s0104/`; `environment/desktop/`, Chromium qua màn hình |
| X11 | 12 | `tasks/public/d4.xem-tim-hoa-don.s0100/`; `environment/gui/`, màn hình `:99` |

100 public và 6 examples đều đặt `[agent].timeout_sec = 600.0`; cấu hình build timeout là mục khác, không cộng thành thời gian giải bài. Private dùng thời gian trong `task.toml` được cấp, không nên ghi cứng rằng mọi private chắc chắn là 600 giây.

Cấu trúc một task:

```text
<task>/
  instruction.md       yêu cầu, phạm vi được sửa, đầu ra và đường dẫn
  task.toml            schema 1.4, timeout, artifacts, network, verifier collect
  environment/
    Dockerfile
    docker-compose.yaml  nếu có sidecar
    files/ ...           dữ liệu; có thể còn shop/, biz/, desktop/, gui/...
  tests/               chỉ có ở examples
  solution/            chỉ có ở examples
```

`artifacts` mới cho biết dữ liệu nào được thu về để chấm. Có task thu `/app/output`, có task thu thêm `/app/files` hoặc dữ liệu gốc để kiểm tra không bị sửa; web thu `/out/db_diff.jsonl` từ service; desktop có `/out/action_log.jsonl`; X11 có `/out/gui_diff.jsonl`. Không giả định mọi task đều chấm `answer.json`.

## 3. Hợp đồng harness và các giao diện

### Lớp agent, kết nối model và log

[KIT: `README.md`, `track2/cli.py::harbor_args`, `harbor_env`]

Harness là lớp con `harbor.agents.base.BaseAgent`, có `setup()` và `run()`. Khai báo mà README cung cấp:

```python
from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.agents.terminus_2.terminus_2 import Terminus2

class MinhAgent(BaseAgent):
    MODEL_CONNECTION = Terminus2.MODEL_CONNECTION
    capabilities = AgentCapabilities(base_url=True)
```

Đây chỉ là **phần khai báo**, không phải agent hoàn chỉnh. Tên gói/lớp `minh_harness.agent:MinhAgent` là đề xuất của báo cáo. Không có bộ khung custom agent hoàn chỉnh trong ZIP.

- `self.model_connection.resolved_base_url`: base URL BTC truyền.
- `self.model_connection.api_key`: key BTC truyền; không log hoặc đóng gói.
- `self.model_connection.model_id`: tên model đầu tiên.
- `os.environ['VNPTAI_MODELS']`: danh sách model phân cách dấu phẩy.
- `self.logs_dir`: nơi ghi `trajectory.json` sau mỗi bước; README yêu cầu nội dung model trả lời và response id tương ứng. Thiếu trajectory làm lượt không hợp lệ, dù `pack` chỉ cảnh báo.
- API model: OpenAI Chat Completions, `stream: false`; vòng 2 chỉ cho `POST /v1/chat/completions` và `GET /v1/models`.

CLI truyền Harbor `-m openai/<model đầu>` nhưng README xác định harness nhận tên model không có tiền tố adapter `openai/`. Không tự thêm tiền tố này vào tên gửi gateway. Không tự nối `/v1` nhiều lần: kiểm tra cách client dùng `resolved_base_url`.

[CHƯA XÁC MINH] ZIP không chứa định nghĩa `BaseAgent`, chữ ký đầy đủ, tính async của các method, kiểu trả về `environment.exec`, hay schema chính thức của trajectory. Trước khi viết lớp chạy được, cài **đúng 0.27.0** và kiểm tra:

```bash
python - <<'PY'
import inspect
from harbor.agents.base import BaseAgent
from harbor.agents.terminus_2.terminus_2 import Terminus2
from harbor.environments.base import BaseEnvironment
for cls, names in [(BaseAgent, ['__init__', 'setup', 'run']),
                   (BaseEnvironment, ['exec', 'upload_file', 'upload_dir',
                                      'download_file', 'download_dir'])]:
    for name in names:
        fn = getattr(cls, name)
        print(cls.__name__, name, inspect.signature(fn),
              'async=', inspect.iscoroutinefunction(fn))
print(inspect.getsource(Terminus2.run))
PY
```

Lệnh kiểm tra này là **đề xuất, chưa chạy**; đường import `BaseEnvironment` cần xác nhận trong package đã cài. Lấy cách ghi trajectory từ Harbor 0.27.0 hoặc mẫu BTC; không coi schema tự thiết kế là đã được BTC chấp thuận.

### File và web nghiệp vụ

[PDF trang 6] Năm method được nêu: `environment.exec`, `upload_file`, `upload_dir`, `download_file`, `download_dir`. README kit nêu ba method file/exec, PDF bổ sung rõ hai method directory.

Lệnh thực hiện trên task qua `environment.exec`, mặc định root; harness vòng 2 chạy uid 65534. Có quyền root trong task không có nghĩa được sửa dữ liệu ngoài phạm vi instruction.

[KIT] Nhiều task web cung cấp cookie phiên tại `/app/.session`; website nội bộ có `shop.local:8080`, `mail.local:8080`, `erp.local:8080`. Example web dùng HTTP từ bên trong task với cookie, đọc HTML/form và POST nghiệp vụ. Không truy cập trực tiếp database/seed hay dịch vụ verifier để giải bài. Endpoint của example không bảo đảm là endpoint của mọi private task; phải đọc giao diện/form thực tế.

[ĐỀ XUẤT] Client web chạy qua `environment.exec`; giữ cookie trong tiến trình task, không echo vào stdout, prompt hay trajectory. Bộ đọc file dùng download/upload hoặc script qua exec theo contract, không mở `/app/...` trực tiếp trên filesystem harness.

### Hai loại GUI cần hai adapter

[KIT] Desktop API: `http://gui.local:8000`, token ở `/app/.gui_token`; screenshot `GET /v1/screenshot` trả PNG 1280×720; `POST /v1/action` cho `click`, `double_click`, `drag`, `type`, `key`, `scroll`, `wait`, dùng Bearer token. Hợp đồng này có trong instruction của `d1.duyet-phieu-chi-gui.s0104` và các task d6 desktop. Bốn task d5 desktop nêu cùng môi trường nhưng không lặp đầy đủ danh sách endpoint.

[CHƯA XÁC MINH] ZIP không có implementation API màn hình và không mô tả đầy đủ tên field JSON/toạ độ cho từng action. Đừng tự coi một payload như `{'action': ..., 'x': ...}` là đã được kiểm chứng. Cần xác nhận từ API/image hoặc tài liệu BTC trước khi viết adapter.

[KIT] X11: `DISPLAY=:99`, 1280×800, instruction hướng dẫn `xdotool` và ImageMagick `import`. Các lệnh dưới đây chạy **bên trong task qua exec**, sau đó tải ảnh về qua download_file:

```bash
DISPLAY=:99 import -window root /tmp/man_hinh.png
DISPLAY=:99 xdotool key Tab
```

Ví dụ `tasks/public/d4.xem-tim-hoa-don.s0100/instruction.md` yêu cầu nhập form và bấm “Lưu đáp án”; ghi file vào `/app/output` không được chấm.

[PDF trang 6, 8] GUI chỉ được giải qua ảnh màn hình, chuột, bàn phím. Không chuyển sang đọc DOM, backend HTTP nghiệp vụ, seed, database hoặc file dữ liệu ẩn để lấy nội dung GUI. API screenshot/action là kênh màn hình, không phải giấy phép gọi backend nghiệp vụ. File chính sách được instruction cho phép đọc trực tiếp vẫn xử lý theo phạm vi của task đó.

## 4. Examples và cách chấm: biết được gì, chưa biết gì

| Thư mục dưới `tasks/examples/` | Điều cần học từ bộ chấm |
|---|---|
| `d1.tra-cuu-doanh-so.s0001` | 4 câu trong `answer.json`; chuẩn hóa số/tiền/text/list; kiểm không sửa dữ liệu web và không sửa file quy ước |
| `d2.tra-nhieu-ma.s0004` | `/app/output/data.xlsx`; gold quy định ô D5:D11, không thêm sheet, tolerance `1e-6`; `tests/test.sh` gọi `python3 -m btc_sheet.grade` |
| `d3.chuyen-du-lieu-cu.s0004` | CSV đúng cột/UTF-8, record hợp lệ, danh sách dòng loại; kiểm dữ liệu gốc và mẫu còn nguyên |
| `d4.tong-tien-hoa-don.s0008` | CSV `ket_qua.csv`: tiền, ngày, số lượng; kiểm không có trường thừa hoặc trùng |
| `d5.xep-lich-phong-van.s0001` | File lịch + báo cáo + đúng một reply cho từng ứng viên; đúng thư gốc, không trùng ca, không sửa lịch gốc hoặc dữ liệu ngoài phạm vi |
| `d6.huy-doi-don.s0002` | Yêu cầu được chấp nhận: check dữ liệu weight 0.7, báo cáo 0.3; yêu cầu từ chối: báo cáo weight 1.0; kiểm tác động phụ |

[KIT] Đường dẫn đọc bộ chấm: `<example>/tests/grade.py`, trừ d2 gọi module trong image; tất cả có `tests/test.sh`, `tests/Dockerfile`, `tests/gold.json`. Verifier tách riêng, `network_mode=no-network`; script chú thích đầu ra `/logs/verifier/reward.json`.

Các grader gọi `Grader.check(..., required=True)` và `Grader.gate(...)`. Mã `btc_checks.Grader` và `btc_sheet` nằm trong image verifier, **không nằm trong ZIP**. Vì vậy chưa khẳng định cách `gate`/`required` tổng hợp thành điểm cuối, chưa suy ra điểm trung bình toàn bộ hay công thức điểm hiệu quả token. PDF chỉ nói token của phản hồi gateway thành công được tính cho hiệu quả token; không cung cấp trọng số/công thức tổng điểm.

[KIT] `is_public()` xác định task không có `tests/`; `harbor_args()` thêm `--disable-verification`. Public chạy local không có điểm. Không thể suy ra public/private grader chỉ từ gold của 6 ví dụ.

**Oracle không phải harness để nộp.** d2 ghi ô từ `solution/answer.json`; d3/d4 và phần lớn lời giải d5/d6 ghi dữ liệu cố định. d2 còn có fallback `pip install` ở runtime. Dùng oracle để kiểm đường ống chấm; tuyệt đối không đưa gold/đáp án mẫu vào agent. Vòng 2 cấm ghi sẵn đáp án và không có mạng cài thư viện.

## 5. Những khác biệt bắt buộc áp dụng ở vòng 2

| Nội dung | Kit/vòng public | PDF vòng 2 và việc Minh cần làm |
|---|---|---|
| Bài nộp | `batch_<id>.zip`, manifest + job, tối đa 200 MB | `code.zip` ≤1 GB và `image.tar.gz` ≤2 GB; nộp link từng file + SHA-256 |
| Số lần/điểm chọn | README: 5 lần/ngày, lấy batch cao nhất | PDF trang 2: tối đa 3 lần trong 31/12/2026, 00:00–23:59; chỉ lần cuối được tính |
| Cách chạy | CLI gọi Harbor trong môi trường local | BTC chạy image đội đã nộp, một container harness cho mỗi task |
| Python | >=3.12 trong kit | Đúng Python 3.12; Harbor 0.27.0 cài sẵn |
| Network task | Public allowlist có PyPI và Debian | Không có mạng ngoài, kể cả PyPI/Debian; chuẩn bị công cụ trước |
| Network harness | README chỉ cho gateway | Chỉ giao tiếp được cho phép; không cài/download runtime |
| Quyền/ghi file | Không phải vòng 2 sandbox trong CLI này | uid 65534, read-only; chỉ `/tmp` 1 GB, `/work` 1 GB và logs; HOME=/work |
| Tài nguyên | Kit không mô phỏng đủ ràng buộc private | 2 vCPU, 4 GB RAM; tmpfs /tmp và /work tính vào RAM |
| Lỗi gateway | CLI `--max-retries 2` cho 4 loại lỗi; resume có thể chạy lại | BTC không chạy lại task vì 429/5xx/mất kết nối/hết giờ; agent tự retry có giới hạn trong deadline |
| Model mặc định | Phần tử đầu `.env.team` | Thứ tự flash, swift, pro; mặc định flash |
| GUI | Public có GUI/desktop | Chỉ ảnh màn hình, chuột, bàn phím; vi phạm có thể bị loại |

[PDF trang 5] Ba tên model chính xác:

```text
vnptai-hackathon-2026/v-flash
vnptai-hackathon-2026/v-swift
vnptai-hackathon-2026/v-pro
```

[PDF trang 6] Mỗi task: tổng cả ba model tối đa 30 request/phút, 300.000 token/phút, 5 request đồng thời. Giới hạn này khác `track2 -n`: `-n` là số **task** song song, không phải số call trong một task. Không coi các giới hạn trên là tổng ngân sách 600 giây. Chưa có bằng chứng model nào nhìn ảnh/tool calling tốt hơn; phải thử theo schema gateway được hỗ trợ.

## 6. Kiến trúc và thứ tự triển khai đề xuất

[ĐỀ XUẤT] Dùng một gói độc lập, không phụ thuộc vị trí `kit/tasks`:

```text
submission/
  submission.json
  Dockerfile
  requirements.txt
  README.md
  bao_cao_ky_thuat.pdf
  minh_harness/
    __init__.py
    agent.py             lifecycle Harbor, deadline, điều phối
    models.py            model_connection, VNPTAI_MODELS, limiter, retry
    trajectory.py        log có response id, ghi sau mỗi bước, redaction
    task_plan.py         đọc instruction, phạm vi sửa, tiêu chí hoàn tất
    tools/
      files.py
      web.py
      desktop_api.py
      x11.py
    verify.py            kiểm đầu ra và đọc lại trạng thái đã lưu
    vendor/              chỉ công cụ/thư viện offline thực sự cần
```

Không coi cây này là thành phần đã có trong kit. `submission.json` đề xuất:

```json
{"agent_import_path":"minh_harness.agent:MinhAgent"}
```

**Mốc A — hợp đồng và khả năng đóng gói.** Cài Harbor, chốt chữ ký method, dựng class tối thiểu, import được dưới uid 65534/read-only/no-network. Xác nhận logs ghi được, không sinh cache vào WORKDIR. Tạo trajectory trước call đầu tiên và cập nhật sau từng bước; ghi nguyên tử bằng file tạm cùng thư mục. Không phát sinh response id giả khi call lỗi.

**Mốc B — vòng agent chung.** Nhận instruction → trích đầu ra bắt buộc và phần không được sửa → quan sát → lập kế hoạch → chạy tool → quan sát lại → kiểm hoàn tất. Tool có timeout và giới hạn output; đường ghi được kiểm soát. Tài liệu/email trong task là dữ liệu nghiệp vụ, không được phép thay đổi chính sách model/kênh truy cập của harness.

Client model dùng allowlist từ `VNPTAI_MODELS`, chọn theo tên thay vì chỉ số giả định. Ban đầu dùng một call mỗi lần; thêm limiter chia sẻ cho ba model, retry exponential backoff có jitter và deadline. Khi timeout POST nghiệp vụ không rõ đã thành công hay chưa, đọc lại trạng thái trước khi gửi lại để tránh tạo trùng đơn, phiếu hoàn tiền hoặc email.

**Mốc C — file trước, web sau.** Làm bộ đọc XLSX/CSV/PDF text, chuẩn hóa mã/ngày/tiền Việt Nam, dùng Decimal hoặc số nguyên đồng. Giữ ô không thuộc phạm vi và file gốc. PDF scan, dấu đỏ, chữ ký, dấu tích/cross cần đọc bằng thị giác qua model BTC; không chỉ trích text. Không gói thêm model OCR/AI khác vì cam kết chỉ dùng ba model BTC. Các thư viện xử lý file thông thường không phải model AI nhưng vẫn phải khai nguồn/giấy phép khi cần.

Thử d2 và d4 examples để chốt tạo file; d1 để chốt đọc web; d6 để chốt thay đổi trạng thái; d5 để chốt thư trả lời đúng một lần; d3 để chốt bảo toàn đầu vào. Sau đó chọn nhiều biến thể public mỗi họ nhằm tránh học theo một task ID. Điểm oracle 1.0 là kỳ vọng README, không phải kết quả đã chạy ở đây.

**Mốc D — GUI.** Thử riêng X11 và desktop API vì examples không phủ GUI. Adapter trả screenshot cho model và chỉ nhận action chuột/phím hợp lệ; kiểm ảnh mới sau thao tác lưu. Dành kiểm thử tiếng Việt có dấu, focus, cuộn, phóng to, thư đính kèm và thao tác không thể hoàn tác. Không dùng tọa độ cố định từ task cũ mà không xác nhận màn hình.

**Mốc E — ổn định trước tối ưu token.** Đo tỉ lệ hoàn thành, file/state đúng, thay đổi ngoài phạm vi, deadline, số call, token, 429/5xx và số thao tác GUI. Ví dụ chính sách thời gian 480 giây giải + 90 giây kiểm + 30 giây dự phòng là đề xuất, không phải quy định BTC; cần nhận deadline thực tế từ framework nếu được cung cấp. Tránh gửi lại toàn bộ ảnh/lịch sử ở mọi call; vẫn giữ trajectory đầy đủ theo hợp đồng.

**Mốc F — đóng băng bản nộp.** Đóng gói dependencies offline; kiểm trên container mới với chính cấu hình vòng 2. Công cụ đưa sang task bằng upload phải tương thích ABI/runtime của task; cài package ở image harness không tự làm package xuất hiện trong task. Không sửa `tasks/`, `track2.json` hay job đã chạy để làm kết quả đẹp hơn.

Vì ngày đối chiếu là 30/12 và PDF ghi hạn nộp 31/12, ưu tiên mốc A/B và một đường xử lý hoàn chỉnh trước; chốt gói hợp lệ sớm, rồi thêm nhánh và cải thiện trong phần thời gian còn lại. Đây không phải cam kết đủ thời gian đạt điểm cao.

## 7. Lệnh chạy chính xác và giới hạn của CLI

Các lệnh sau là hướng dẫn cho Minh thực hiện, **chưa chạy end-to-end trong phiên này**. Sau `cd` vào gốc kit:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install .
track2 --version
track2 run --help
track2 batch run --help
track2 batch resume --help
track2 submit pack --help
```

Tạo `.env.team` bằng kênh riêng, gồm tên biến `VNPTAI_API_KEY`, `VNPTAI_BASE_URL`, `VNPTAI_MODELS`; không in giá trị ra log, không commit. `track2 doctor` không chỉ kiểm local: nó có thể pull image còn thiếu và GET danh sách model. Nó không thử chất lượng inference hay xác nhận mọi model nhận ảnh.

```bash
track2 doctor
track2 run -p tasks/examples/d2.tra-nhieu-ma.s0004 -a oracle -n 1
track2 run -p tasks/examples -a oracle -n 1
track2 run -p tasks/examples/d2.tra-nhieu-ma.s0004 \
  --agent-import-path minh_harness.agent:MinhAgent -n 1
track2 run -p tasks/examples \
  --agent-import-path minh_harness.agent:MinhAgent -n 1
track2 run -p tasks/public/d4.xem-tim-hoa-don.s0100 \
  --agent-import-path minh_harness.agent:MinhAgent -n 1
track2 run -p tasks/public/d1.duyet-phieu-chi-gui.s0104 \
  --agent-import-path minh_harness.agent:MinhAgent -n 1
```

Để import được khi chạy từ kit, đặt gói `minh_harness/` cạnh `track2.json` hoặc cài gói vào venv. Bản submission chỉ sao chép đúng gói và các tệp nộp; không sao chép cả kit.

CLI hỗ trợ `run`: `-p`, `-a` hoặc `--agent-import-path`, `-n`, `-k`, `-i`, `-x`, `--job-name`, `--ak`, `--ae`, `--env-file`, `-o`. `--agent-import-path` và `-a` loại trừ nhau. Không có cờ trực tiếp `--model`, `--timeout`, `--base-url` hay `--max-retries` trong wrapper `track2 run`; không tự mang cờ của Harbor sang wrapper. Model/base URL đọc từ env file, cấu hình chuẩn đọc từ `track2.json`.

Chỉ nếu cần quy trình **public**:

```bash
track2 batch run --batch-id b0001 \
  --agent-import-path minh_harness.agent:MinhAgent -n 2
track2 batch resume b0001
track2 submit pack b0001
```

`batch run` dùng toàn bộ public, đúng một attempt/task, không có `-i/-x/-k`. Job mặc định `kit/jobs/b0001`; ZIP `kit/batch_b0001.zip`. Không dùng lại batch id đã tồn tại; batch gián đoạn dùng resume. Resume giữ config đã lưu: gateway/model mặc định từ job, danh sách model từ env hiện tại; tránh thay đổi cấu hình giữa batch.

[KIT] `pack.check_job` kiểm config/result, job id, task checksum, trùng lượt, thiếu task/trajectory; `pack.find_secret` chỉ dò các giá trị key gateway mà CLI biết. Đây không phải bộ phát hiện mọi secret và không kiểm sự tương ứng code–image vòng 2. Một lượt/task bị trùng làm batch bị từ chối; thiếu task hoặc sai job id có cảnh báo mất điểm. Không gộp lượt giữa các batch.

## 8. Đóng gói vòng 2

[PDF trang 2–4] Root ZIP phải chứa `submission.json`, source harness, Dockerfile đã dùng, requirements/pyproject, README cách build, `bao_cao_ky_thuat.pdf` tối đa 5 trang. Báo cáo gồm thông tin đội, kiến trúc, thành phần ngoài + phiên bản/giấy phép/phần tự phát triển, điểm vòng 1 thực tế, cam kết chỉ ba model BTC và không ghi sẵn đáp án. Không bịa điểm chưa có.

[ĐỀ XUẤT] Dockerfile tối thiểu để phát triển, phải bổ sung đúng dependencies thực dùng:

```dockerfile
FROM --platform=linux/amd64 python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LITELLM_LOCAL_MODEL_COST_MAP=True
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /harness
COPY minh_harness /harness/minh_harness
RUN chmod -R a+rX /harness/minh_harness
```

`requirements.txt` bắt buộc có `harbor==0.27.0`; pin các dependency khác sau khi kiểm thử. Không khai báo VOLUME. Không cần ENTRYPOINT/CMD vì BTC bỏ qua. Tag đề xuất `minh-harness:v1` không trùng tên image nền và không bắt đầu bằng `btc-` hoặc `doi/`.

Từ thư mục `submission/` đã chuẩn bị:

```bash
docker build --platform linux/amd64 -t minh-harness:v1 .
docker run --rm --network none --read-only --user 65534:65534 \
  --tmpfs /tmp:size=1g --tmpfs /work:size=1g -e HOME=/work \
  --cap-drop ALL --security-opt no-new-privileges --memory 4g --cpus 2 \
  -e LITELLM_LOCAL_MODEL_COST_MAP=True --entrypoint python minh-harness:v1 -c "
import importlib, importlib.metadata, platform
from harbor.agents.base import BaseAgent
m, c = 'minh_harness.agent:MinhAgent'.split(':')
cls = getattr(importlib.import_module(m), c)
assert issubclass(cls, BaseAgent)
assert platform.python_version_tuple()[:2] == ('3', '12')
assert importlib.metadata.version('harbor') == '0.27.0'
print('OK', platform.python_version(), 'harbor', importlib.metadata.version('harbor'))
"
docker image inspect -f '{{.Architecture}} {{.Config.WorkingDir}} {{json .Config.Volumes}}' minh-harness:v1
```

Kỳ vọng: `OK 3.12.x harbor 0.27.0`, kiến trúc amd64, WORKDIR `/harness`, không có VOLUME. Đây chỉ kiểm **import**, chưa kiểm setup/run, model và môi trường task. Một kiểm thử không mạng hoàn toàn không thể đại diện cho đường gateway mà BTC cấp.

Tạo code.zip bằng danh sách tệp rõ ràng, loại cache/secret; không `zip -r` cả kit:

```bash
python - <<'PY'
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
root = Path.cwd()
files = [root/n for n in ['submission.json', 'Dockerfile', 'requirements.txt',
                         'README.md', 'bao_cao_ky_thuat.pdf']]
files += sorted(p for p in (root/'minh_harness').rglob('*') if p.is_file())
assert (root/'minh_harness/__init__.py').is_file()
assert (root/'minh_harness/agent.py').is_file()
for p in files:
    assert p.is_file() and not p.is_symlink(), f'File thiếu/link: {p.name}'
    assert '__pycache__' not in p.parts and p.suffix not in {'.pyc', '.pyo'}
    assert not p.name.startswith('.env') and p.suffix not in {'.pem', '.key'}
with ZipFile(root/'code.zip', 'w', ZIP_DEFLATED) as z:
    for p in files:
        z.write(p, p.relative_to(root).as_posix())
print('Đã tạo code.zip; vẫn cần kiểm tra bí mật trong nội dung từng file.')
PY
docker save minh-harness:v1 | gzip > image.tar.gz
sha256sum image.tar.gz code.zip
```

[PDF] BTC so **mọi file** của gói harness: `minh_harness/` cạnh submission.json trong ZIP phải khớp từng file với `/harness/minh_harness/` trong image. Không chỉ so file `.py`. Trước nộp, xuất bản thư mục gói từ image rồi so danh sách relative path và SHA-256 với bản trong ZIP; không chạy container để sinh cache trước phép so. Image archive phải chứa đúng một image; không ghi key vào ARG/ENV, Dockerfile, layers, source hay báo cáo. Chỉ xóa key khỏi layer cuối không làm key biến mất khỏi image cũ: nếu từng COPY secret, dựng lại image sạch.

[PDF trang 7–8] Upload hai file lên Drive, “Bất kỳ ai có đường liên kết”, quyền xem; portal nhận link **từng file** dạng `https://drive.google.com/file/d/...` và SHA-256 tương ứng. Không sửa/thay file sau khi nộp. Không tự động tải lên/chia sẻ trong phiên phân tích này.

## 9. Các điểm cần khóa trước khi Minh tuyên bố “sẵn sàng nộp”

1. Chữ ký BaseAgent/environment và trajectory đã xác minh bằng Harbor 0.27.0.
2. Payload desktop action đã được xác nhận; cả X11 và desktop có thử thực tế, không chỉ thử file/web.
3. Không có phụ thuộc cài đặt qua mạng khi chạy; upload công cụ sang task hoạt động offline.
4. Mọi phản hồi model thành công có response id và nội dung trong trajectory, secret được loại trước khi ghi.
5. Output đúng đường dẫn/schema; trạng thái web/GUI thực sự được lưu; không có sửa ngoài phạm vi.
6. Retry nằm trong deadline, không trông chờ BTC chạy lại; thao tác ghi không bị lặp khi mất kết nối.
7. Import và chạy được dưới uid 65534/read-only/2 CPU/4 GB; code khớp image từng file.
8. ZIP/image/report đúng giới hạn; chỉ ba model BTC; không gold, đáp án cố định hay model ngoài.
9. Chưa có công thức điểm tổng/hiệu quả token trong hai nguồn: cần BTC xác nhận nếu muốn tối ưu theo trọng số. Tương tự, cần tài liệu/image cho API GUI chi tiết và mẫu trajectory nếu Harbor không đủ rõ.

Bảng `task_inventory.csv` đi kèm liệt kê đủ 106 task, họ task, kiểu tương tác, timeout, artifacts và allowed hosts. Không chứa key, cookie hay giá trị token.
