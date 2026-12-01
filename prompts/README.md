# Prompt định tuyến

Các phiên bản `prompt_classifier*.md` chứa chỉ dẫn cho classifier F01. Code nạp prompt theo phiên bản được cấu hình trong [dịch vụ classifier](../src/services/prompt_classifier.py).

Khi thử prompt mới, giữ nguyên file của phiên bản đã có bằng chứng và tạo file cho phiên bản mới. Nội dung prompt tham gia fingerprint F01 dùng để đối chiếu bằng chứng hồi quy trước khi kích hoạt policy. Xem [đặc tả F01](../specs/002-f01-prompt-routing/spec.md) và [hướng dẫn eval](../eval/README.md).
