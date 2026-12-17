# V2 — Tài liệu kiểm thử trên chứng chỉ IELTS mới

**Trạng thái:** kế hoạch và mẫu ghi kết quả; chưa có tập ảnh V2 độc lập để chấm. V1 và checkpoint đang dùng được mô tả trong `IELTS_AI_HANDOFF.md`.

## Mục tiêu

Đo chất lượng của pipeline hybrid trên **tài liệu thật chưa từng dùng** để train, chọn checkpoint, sửa code hoặc thử OCR. Trả lời riêng ba câu hỏi: trường nào đúng, lỗi bắt đầu ở OCR/model/code/validation, và tốc độ xử lý có chấp nhận được không.

## Chuẩn bị tập ảnh

1. Đặt ảnh/PDF mới trong một thư mục riêng, ví dụ `IELTS_V2_TEST/`. Không sao chép các ảnh `1`–`22` từ tập V1. Giữ file gốc; nếu có nhiều bản của cùng một chứng chỉ, chỉ lấy một bản vào tập test.
2. Ẩn thông tin cá nhân trước khi chia sẻ ra ngoài máy nếu cần. Việc ẩn không được che các trường dự định chấm. Ghi lại kích thước ảnh, định dạng, ảnh chụp/scan và tình trạng mờ, nén, cắt mép.
3. Một người đối chiếu ảnh và ghi đáp án chuẩn trước khi chạy AI. Trường không thể đọc chắc bằng mắt ghi `null` và nêu lý do trong biên bản; không dùng dự đoán AI để điền đáp án.
4. Ảnh không thể đọc các trường cốt lõi bằng mắt, như ảnh 18 ở V1, đưa vào nhóm **stress test** riêng. Không đưa vào mẫu số độ chính xác chính.
5. Khóa danh sách file và đáp án trước khi chạy. Nếu dùng kết quả của một ảnh để sửa code/chọn tham số, chuyển ảnh đó sang tập phát triển và thay bằng ảnh test mới.

## Mẫu đáp án chuẩn

Script `evaluate_real_ielts.py` đọc các file `*ground_truth.json` trong `--truth-dir`. Ví dụ cấu trúc tương thích:

```json
{
  "1.jpg": {
    "certificate_type": "IELTS",
    "test_report_form_number": "24VN513882DAMC104A",
    "centre_number": "VN104",
    "test_date": "03/AUG/2024",
    "candidate_number": "513882",
    "candidate_id": "P03223415",
    "family_name": "DAM",
    "given_name": "CHI DUNG",
    "date_of_birth": "28/08/2013",
    "sex": "M",
    "nationality": "VIET NAM",
    "first_language": "VIETNAMESE",
    "test_type": "ACADEMIC",
    "listening_band": "8.5",
    "reading_band": "8.5",
    "writing_band": "7.5",
    "speaking_band": "7.0",
    "overall_band": "8.0"
  }
}
```

Thay ví dụ bằng giá trị đọc từ chính ảnh. Trường khó đọc đặt `null`; script bỏ trường đó khỏi mẫu số. Không đưa ảnh không có đáp án chuẩn vào tỉ lệ chính. Với mã TRF và Candidate ID, giữ nguyên từng chữ số, chữ cái và dấu gạch để chấm nguyên chuỗi.

## Cách chạy và giữ bằng chứng

V1 cố định: SCANOVA hybrid, FUNSD `nielsr/layoutlmv3-finetuned-funsd`, model điểm `layoutlmv3-ielts-trf-preserved`, cùng bản code và OCR hiện tại. Không sửa code trong lúc chấm V2. Ghi hash commit hoặc trạng thái Git, đường dẫn checkpoint, ngày chạy và thư mục ảnh.

```bash
cd /Users/nguyenthanhthao/Documents/GitHub/SCANOVA
backend/ocr_service/.venv/bin/python backend/ocr_service/evaluate_real_ielts.py "/duong/dan/IELTS_V2_TEST" \
  --truth-dir "/duong/dan/IELTS_V2_GROUND_TRUTH" \
  --output-dir backend/ocr_service/evaluation/v2_test
```

Script lưu `results.jsonl` với `raw_result`, `result`, `sources`, `validation`, `rereads`, OCR bổ sung và so sánh từng trường (`correct` bỏ dấu câu/khoảng trắng; `exact` so nguyên chuỗi). Vì script hiện nhận tên file đánh số như `1.jpg`, `2.webp`, ... nên cần đổi tên **trên bản sao trong thư mục V2** theo số thứ tự, đồng thời dùng đúng tên ấy trong đáp án. Không đổi tên ảnh V1. V2 không truyền `--exclude`, nên ảnh V2 tên `18.jpg` vẫn được chạy bình thường.

## Chỉ số và bảng phân tích

| Chỉ số | Cách báo cáo |
|---|---|
| Tỷ lệ xử lý thành công | Số file trả kết quả / số file V2 đủ điều kiện. |
| Độ đúng trường | Đúng/tổng có đáp án, tách `exact` và `correct`; báo theo từng trường và theo ảnh. |
| Điểm IELTS | Đúng từng kỹ năng và Overall, đồng thời báo số ca không khớp quy tắc làm tròn. |
| Mã định danh | Chấm nguyên chuỗi TRF, Centre Number, Candidate Number, Candidate ID; không bỏ dấu gạch. |
| Thời gian | Giây/ảnh, trung vị và ảnh chậm nhất; tách thời gian OCR/model nếu có log. |
| Nguyên nhân sai | OCR thiếu/sai chữ hoặc box; model gán nhãn sai; code ghép sai; validation sửa sai; không kết luận được. Kèm token/box hoặc ảnh crop làm bằng chứng. |

Khi một trường sai, kiểm tra theo thứ tự: ảnh gốc → OCR mobile/medium và box → nhãn FUNSD hoặc IELTS → `form_raw_result`/`raw_result` → `result`/`validation`/`rereads`. Không quy lỗi cho model chỉ từ JSON cuối.

## So sánh checkpoint và quyết định V2

Đầu tiên chấm V1 hybrid đang cấu hình. Sau khi khóa đáp án và lưu kết quả, có thể chạy lại **cùng code, OCR, ảnh và quy tắc chấm** với checkpoint khác bằng cách chuẩn bị bản code/checkpoint riêng; đường dẫn checkpoint điểm đã cố định trong repo nên không còn biến môi trường để đổi. So theo từng trường điểm, số lỗi mới phát sinh và thời gian. Không chọn checkpoint bằng chính tập test rồi tiếp tục báo tập ấy là test độc lập; nếu phải chọn, dùng tập validation riêng.

V2 chỉ được coi là tiến bộ khi giảm lỗi trên tài liệu mới mà không tăng lỗi nghiêm trọng ở mã số/điểm và không tự tạo giá trị từ ảnh không đọc được. Nếu ảnh quá xấu, kết quả `null` kèm yêu cầu kiểm tra thủ công là kết quả đúng về mặt vận hành.
