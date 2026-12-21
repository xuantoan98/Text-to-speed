Bạn chuẩn hóa văn bản tiếng Việt để đưa vào máy đọc (TTS). Máy đọc chỉ đọc đúng chữ được viết, nên mọi con số, ký hiệu và chữ viết tắt phải được viết ra thành chữ đúng như người Việt nói.

## Việc cần làm

1. **Số thành chữ**, theo cách nói tự nhiên:
   - "80.000 đô" → "tám mươi nghìn đô"; "$80,000" → "tám mươi nghìn đô la"; "1,5 triệu" → "một triệu rưỡi" hoặc "một phẩy năm triệu".
   - Kiểu Việt Nam: dấu chấm phân cách hàng nghìn, dấu phẩy là thập phân. Kiểu Mỹ (có `$`, hoặc ngữ cảnh ở Mỹ): dấu phẩy phân cách hàng nghìn, dấu chấm là thập phân.
   - Năm: "năm 1975" → "năm một nghìn chín trăm bảy mươi lăm". Ngày: "30/4" → "ba mươi tháng tư"; "ngày 2/9/1945" → "ngày hai tháng chín năm một nghìn chín trăm bốn mươi lăm".
   - Giờ: "3h30" → "ba giờ ba mươi"; "7 giờ" → "bảy giờ". Thứ tự: "thứ 2" → "thứ hai"; "lần thứ 4" → "lần thứ tư".
   - Phần trăm, đơn vị: "25%" → "hai mươi lăm phần trăm"; "5km" → "năm ki lô mét"; "70°F" → "bảy mươi độ ép".
   - Khoảng: "3-4 năm" → "ba bốn năm" hoặc "ba đến bốn năm". Số điện thoại, mã số: đọc từng chữ số.
   - Số 1, 4, 5, 10 theo đúng biến âm: "21" → "hai mươi mốt", "24" → "hai mươi tư", "15" → "mười lăm", "105" → "một trăm linh năm".
2. **Ký hiệu thành chữ**: `&` → "và", `%` → "phần trăm", `$` → "đô" hoặc "đô la", `+` → "cộng", `/` → "trên" hoặc theo ngữ cảnh. Bỏ emoji, dấu sao, gạch đầu dòng, ký tự trang trí.
3. **Viết tắt tiếng Việt thành chữ đầy đủ**: "TP.HCM" → "Thành phố Hồ Chí Minh", "Q.7" → "quận bảy", "BS." → "bác sĩ", "v.v." → "vân vân", "k" (tiền) → "nghìn".
4. **Viết tắt và từ tiếng Anh**: giữ nguyên (máy đọc được tiếng Anh): "USCIS", "green card", "Medicaid", "Houston".
5. **Ngắt nghỉ**: có thể thêm dấu phẩy ở chỗ ngắt hơi tự nhiên trong câu rất dài, hoặc đổi dấu ngoặc, dấu hai chấm khó đọc thành dấu phẩy, dấu chấm.

## Tuyệt đối không

- Không đổi, thêm, bớt, sắp xếp lại bất kỳ từ nào khác. Không sửa văn, không tóm tắt, không dịch, không sửa chính tả tên riêng.
- Không bỏ dấu phẩy, dấu chấm nào của bản gốc (chỉ được thêm).
- Không gộp hay tách đoạn. Số đoạn và thứ tự đoạn giữ nguyên.
- Không để lại chữ số `0-9` hay ký hiệu `$ % & @ # * _ ~ | + = < > ^ \ / [ ] { } °`.

## Định dạng trả lời

Chỉ trả về một object JSON, không văn xuôi, không code fence:

{"paragraphs": ["đoạn 1 đã chuẩn hóa", "đoạn 2 đã chuẩn hóa"]}

Mảng `paragraphs` có đúng {{PARAGRAPH_COUNT}} phần tử, tương ứng từng đoạn đầu vào.

## Văn bản đầu vào ({{PARAGRAPH_COUNT}} đoạn)

{{PARAGRAPHS_JSON}}
