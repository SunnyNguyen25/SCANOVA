# Biên bản bàn giao V1 — AI trích xuất IELTS

**Cập nhật:** 16/12/2026. **Phạm vi:** repo SCANOVA là bản thử chức năng; checkpoint điểm IELTS đã được cố định trong SCANOVA, còn DACN chứa dữ liệu, mã train và các checkpoint khác. Đây là trạng thái thử nghiệm, chưa phải kết quả trên tập ảnh mới độc lập.

## 1. Kết luận và cấu hình nên dùng

**Dùng luồng hybrid hiện có của SCANOVA cho lần thử tiếp theo.** Luồng này dùng checkpoint FUNSD công khai để lấy thông tin biểu mẫu, checkpoint IELTS `layoutlmv3-ielts-trf-preserved` để lấy năm điểm, cùng OCR theo vùng, ghép trường và validation. `hybrid` là pipeline kết hợp, **không phải một checkpoint riêng**.

| Thành phần | Đang dùng | Vai trò |
|---|---|---|
| Biểu mẫu | `nielsr/layoutlmv3-finetuned-funsd` | Gán `HEADER`/`QUESTION`/`ANSWER`; code ghép thành trường IELTS. Chưa fine-tune riêng cho IELTS. |
| Điểm số | `backend/ocr_service/models/layoutlmv3-ielts-trf-preserved` (trong SCANOVA, Git LFS) | Gán nhãn Listening, Reading, Writing, Speaking, Overall từ từ OCR và box. |
| OCR thông tin | PaddleOCR v5 mobile | Nhanh hơn; đầu vào của FUNSD. |
| OCR điểm | PaddleOCR v6 medium | Lấy word box thật; đọc lại vùng điểm khi cần. |

`.env` của SCANOVA hiện có `VITE_IELTS_EXTRACTOR=hybrid`; frontend gọi `POST /extract/hybrid`. Checkpoint điểm được cố định tại `backend/ocr_service/models/layoutlmv3-ielts-trf-preserved` (phát hành qua Git LFS), code không đọc biến môi trường hay đường dẫn checkpoint ngoài repo. Không đổi sang `two-layouts` chỉ vì điểm model-only cao hơn: chưa có phép thử hybrid cùng điều kiện chứng minh checkpoint đó giúp tổng pipeline tốt hơn.

## 2. Các checkpoint khác nhau thế nào

Các checkpoint dưới đây nằm trong `/Users/nguyenthanhthao/Downloads/DACN/backend/models/`. Số train lấy từ `evaluation.json` của từng checkpoint; kết quả 17/21 lấy từ các file `final_holdout_*_evaluation.json` trong DACN. **Ảnh 17/21 sau đó đã được xem để sửa code, vì vậy các kết quả hiện nay trên chúng không còn là test mù.**

| Checkpoint | Dữ liệu/nhãn chính | Đúng trên ảnh 17, 21 (31 trường có đáp án) | Vai trò |
|---|---|---:|---|
| `layoutlmv3-base` | Pretrain, chưa có head IELTS được huấn luyện | Không chấm | Điểm khởi đầu để fine-tune. |
| `layoutlmv3-ielts` | 4 ảnh thật train, 1 validation, 1 test; 23 nhãn | Checkpoint cũ trong báo cáo: **7/31** | Mẫu ban đầu, dữ liệu quá ít. |
| `layoutlmv3-ielts-finetuned` | Fine-tune giai đoạn đầu; 24 nhãn | **10/31** | Bản kế tiếp, vẫn thiếu bố cục quốc tế. |
| `layoutlmv3-ielts-international` | 8 ảnh giả quốc tế + 4 ảnh thật; 24 nhãn | **15/31** | Bổ sung biến thiên tên/quốc tịch. |
| `layoutlmv3-ielts-trf` | 71 ảnh giả TRF đúng hàng điểm + 15 giả cũ + 8 giả quốc tế + 4 thật; 25 nhãn | **18/31** | Đã thêm nhãn và bố cục TRF, nhưng head mới từng được khởi tạo lại khi số nhãn đổi. |
| `layoutlmv3-ielts-trf-preserved` | Cùng 98 ảnh train; 25 nhãn, giữ trọng số 24 nhãn cũ và chỉ khởi tạo nhãn mới | **24/31** | Checkpoint điểm đang dùng trong hybrid. |
| `layoutlmv3-ielts-two-layouts` | 71 giả TRF bố cục A + 42 giả bố cục B + 4 thật; 25 nhãn | **27/31** | Tốt nhất trong các checkpoint DACN chạy đơn trên 17/21; chưa chứng minh tốt nhất trong hybrid. |

Các số 7/31 đến 27/31 là **model IELTS chạy riêng trong DACN**, không bao gồm logic FUNSD + quy tắc SCANOVA mới. Không so các hàng này như thể chúng cùng một pipeline với hybrid. `layoutlmv3-ielts-trf-preserved` và `two-layouts` đều dừng ở epoch 1 theo `evaluation.json`; token F1 validation lần lượt khoảng 0,769 và 0,795. Validation chỉ có 2 ảnh, nên không nên dùng chênh lệch F1 nhỏ để kết luận tổng quát.

## 3. Kết quả pipeline đã chạy

| Luồng | Cùng ảnh 17 + 21 | Ghi chú |
|---|---:|---|
| DACN `two-layouts` model-only | 27/31 | Mốc tốt nhất của một checkpoint chạy riêng trong DACN. |
| FUNSD + code ghép hiện tại, trước khi dùng model điểm/validation | 20/31 | Lấy từ `form_raw_result` của lần chạy SCANOVA mới nhất. |
| **SCANOVA hybrid hiện tại** | **31/31** | Sau sửa ghép trường và validation. |

Lần chạy đầy đủ cuối trước khi thêm nhánh đọc lại điểm mới: 22/22 ảnh xử lý thành công. Trong đó 12 ảnh có đáp án đã kiểm tra trực quan, gồm 206 trường được chấm: **206/206 sau chuẩn hóa chữ hoa, khoảng trắng và dấu câu; 198/206 nếu so nguyên chuỗi**. Trong tám chỗ lệch nguyên chuỗi, bảy chỗ khác khoảng trắng, một Candidate ID ở ảnh 8 thiếu dấu gạch do OCR mobile. Đây là **số liệu trên bộ ảnh đã dùng để phát hiện/sửa lỗi**, không phải độ chính xác dự kiến trên ảnh mới.

Ảnh 18 quá mờ, không xác định được điểm Reading đáng tin; khi chạy lại V1, truyền `--exclude 18.jpg` để loại khỏi test mà không xóa file gốc. Ảnh 21 có Reading `null` và **không có đáp án được chấm**. Mười ảnh `2, 4, 6, 7, 9, 13, 16, 18, 19, 20` chưa có đáp án trực quan được xác nhận; sau khi loại 18, còn chín ảnh chạy nhưng chưa chấm. Một số ảnh độ phân giải rất thấp chỉ trả vài trường.

Sau lần chạy 22 ảnh trên, đã thêm nhánh đọc lại năm ô điểm khi chúng mâu thuẫn quy tắc Overall. Đã thử trên ô Listening thật của ảnh 17 và ô Reading mờ của ảnh 18, cùng kiểm tra lại luồng đầy đủ cho ảnh 17/21; **chưa chạy lại toàn bộ tập sau thay đổi này**. Vì vậy file kết quả 22 ảnh là mốc trước nhánh đọc lại điểm mới.

## 4. Đường đi quan trọng trong code

| File trong SCANOVA | Chức năng cần biết |
|---|---|
| `backend/ocr_service/hybrid_extractor.py` | `extract_hybrid_images`: gọi FUNSD, OCR/model điểm, lấy tên theo vị trí, hợp nhất các trường, fallback điểm hợp lệ, rồi validation. `score_words` dùng Paddle v6 medium, có crop 4x phục hồi Listening bị OCR bỏ sót. API `/extract/hybrid`. |
| `backend/ocr_service/layoutlm_extractor.py` | `ocr_words`, `predict_with`, `group_entities`, `link_question_answers`, `_match_field`, `demo_fields`. Code ghép đã sửa Candidate ID, Sex, Certificate Type, Candidate Number. `validate_with_reread` phối hợp kiểm tra và OCR đọc lại. |
| `backend/ocr_service/ielts_validation.py` | Kiểm tra định dạng, mã TRF, thông tin chéo, điểm IELTS và làm tròn Overall; không tự hiểu chuỗi hai chữ số `10` là `1.0`. |
| `backend/ocr_service/evaluate_real_ielts.py` | Chạy thư mục ảnh thật, so với các file `*ground_truth.json` của DACN, lưu từng ảnh; dùng `--exclude 18.jpg` khi chạy V1. |
| `frontend/lib/ocr.ts`, `.env` | Chọn API hybrid từ biến `VITE_IELTS_EXTRACTOR`; checkpoint điểm cố định trong `backend/ocr_service/models/layoutlmv3-ielts-trf-preserved`. |
| DACN `backend/ocr_service/train_layoutlmv3.py` | Fine-tune token classification từ labeled JSONL; `--keep-certificate-label` và logic giữ trọng số head cũ khi thêm nhãn. Không dùng để train FUNSD trong luồng SCANOVA hiện tại nếu chưa chuẩn bị nhãn và phép thử mới. |

Khi điểm không khớp, nhánh mới cắt từng ô có bounding box, phóng 4x, thử tương phản/độ nét, cho Paddle v5 mobile và v6 medium đọc lại. Chỉ thay **một** điểm khi cả hai OCR có ứng viên ổn định và chỉ **một** cách thay làm cả năm điểm đúng quy tắc IELTS. Bằng chứng ở `rereads.score_consistency`; khi mờ hoặc nhiều phương án, giữ giá trị và đánh dấu cần xem. Nếu điểm thiếu mà không có box, như Reading ảnh 21, nhánh này không thể tự phục hồi.

## 5. File kết quả và cách kiểm tra lại

- Kết quả đầy đủ trước nhánh điểm mới: `backend/ocr_service/evaluation/real_ielts_22_after_mapping/results.jsonl` và `report.md`.
- Chẩn đoán OCR/model/code cho các lỗi cũ: `backend/ocr_service/evaluation/real_ielts_22/field_mapping_diagnosis.md` và `funsd_debug.json`.
- Đáp án trực quan: DACN `backend/ocr_service/evaluation/*ground_truth.json`. Không coi `review.csv` hoặc JSON AI cũ là nhãn chuẩn nếu chưa đối chiếu ảnh.

Chạy lại từ root SCANOVA trên máy này (21 ảnh do chủ động loại 18):

```bash
cd /Users/nguyenthanhthao/Documents/GitHub/SCANOVA
backend/ocr_service/.venv/bin/python backend/ocr_service/evaluate_real_ielts.py /Users/nguyenthanhthao/Downloads/IELTS \
  --truth-dir /Users/nguyenthanhthao/Downloads/DACN/backend/ocr_service/evaluation \
  --exclude 18.jpg \
  --output-dir backend/ocr_service/evaluation/real_ielts_after_score_reread
```

Script chạy **OCR/model thật**, không reuse kết quả. Đối chiếu `raw_result`, `result`, `sources`, `validation`, `rereads`, `score_ocr_supplemental` từng ảnh. Với mã số, dùng so khớp nguyên chuỗi; không để phép chấm bỏ dấu câu che lỗi dấu gạch.

## 6. Việc cần làm tiếp

1. Xác nhận đáp án bằng mắt cho chín ảnh chưa chấm; giữ 18 ngoài tập test. Không gán nhãn từ kết quả AI chưa xác nhận.
2. Lấy thêm ảnh thật độc lập, tách theo tài liệu gốc; giữ nguyên tập test và không dùng kết quả của nó để sửa code/chọn checkpoint. Bộ 12 ảnh hiện tại là tập phát triển.
3. Chạy cùng **một pipeline hybrid** với `trf-preserved` và `two-layouts` trên tập test độc lập, giữ OCR/code cố định. So đúng từng trường, điểm, mã số nguyên chuỗi, thời gian xử lý và lỗi OCR.
4. Chỉ fine-tune thêm khi tập mới chỉ ra lỗi gán nhãn model còn tái diễn. Lỗi OCR thiếu dấu gạch/điểm mờ và lỗi ghép trường cần xử lý đúng tầng. Khi train tiếp, dùng nhãn từ + box đã kiểm tra, giữ checkpoint cũ làm baseline và không ghi đè nó.
