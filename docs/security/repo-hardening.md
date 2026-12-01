# Checklist bảo mật repo P-135 cho admin

Tài liệu này liệt kê các cài đặt GitHub cần bật cho `AI20K-Build-Phase-Cohort-5/P-135`. Chỉ admin repo hoặc admin tổ chức thực hiện. Coding agent và thành viên không có quyền admin không tự đổi các cài đặt này.

Đánh dấu từng mục khi xong và ghi người làm, ngày làm vào cột cuối.

## 1. Bảo vệ nhánh `develop` và `main`

Vào **Settings → Branches → Add branch ruleset** (hoặc *Branch protection rules*), tạo một rule cho mỗi nhánh với các tuỳ chọn sau.

| Cài đặt | Giá trị | Lý do | Xong |
| --- | --- | --- | --- |
| Require a pull request before merging | Bật | Không ai push thẳng lên nhánh chính | |
| Required approvals | ≥ 1 | Mỗi thay đổi có ít nhất một người review | |
| Dismiss stale approvals when new commits are pushed | Bật | Commit mới sau khi duyệt phải được duyệt lại | |
| Require review from Code Owners | Bật | Dùng `.github/CODEOWNERS` hiện có | |
| Require status checks to pass | Bật, chọn job `backend` và `frontend` của workflow CI | Không merge khi test, lint hoặc audit đỏ | |
| Require branches to be up to date before merging | Bật | Tránh merge code chưa chạy CI trên nền mới nhất | |
| Require conversation resolution | Bật | Góp ý review phải được xử lý | |
| Block force pushes | Bật | Không viết lại lịch sử nhánh chính | |
| Restrict deletions | Bật | Không xoá nhầm nhánh chính | |
| Do not allow bypassing the above settings | Bật (kể cả admin) | Quy tắc áp dụng cho mọi người | |

Với `main`, cân nhắc thêm **Restrict who can push** chỉ cho Tech Lead merge PR release từ `develop`.

## 2. Xác thực hai lớp (2FA)

| Việc | Hạn | Xong |
| --- | --- | --- |
| Mọi thành viên bật 2FA trên tài khoản GitHub (ứng dụng TOTP hoặc passkey, không dùng SMS nếu có lựa chọn khác) | Trước 05/01/2027 | |
| Admin tổ chức bật **Require two-factor authentication** trong *Organization settings → Authentication security* | Sau khi mọi thành viên đã bật, trước 05/01/2027 | |
| Rà danh sách thành viên và collaborator, gỡ tài khoản không còn tham gia dự án | Mỗi tháng | |

Bật yêu cầu 2FA cho tổ chức sẽ gỡ những thành viên chưa bật 2FA. Thông báo trước cho cả nhóm ít nhất một tuần.

## 3. Quét secret

Vào **Settings → Code security and analysis** (hoặc *Advanced Security*).

| Cài đặt | Xong |
| --- | --- |
| Secret scanning | |
| Push protection (chặn push chứa secret đã biết dạng) | |
| Validity checks cho secret tìm thấy (nếu có) | |

Khi GitHub báo secret: xoay key trước theo [SECURITY.md](../../SECURITY.md#quy-trình-xoay-key), sau đó mới đóng cảnh báo. Không đóng cảnh báo với lý do "false positive" khi chưa kiểm tra giá trị với chủ key.

## 4. Phụ thuộc

| Cài đặt | Xong |
| --- | --- |
| Dependency graph | |
| Dependabot alerts | |
| Dependabot security updates | |
| Dependabot version updates (dùng `.github/dependabot.yml`: pip, npm, github-actions, hằng tuần, nhắm `develop`) | |

PR của Dependabot đi qua CI như mọi PR khác. Người review kiểm tra changelog trước khi merge bản nâng major.

## 5. GitHub Actions

| Cài đặt | Xong |
| --- | --- |
| *Settings → Actions → General → Workflow permissions*: **Read repository contents** (không cấp write mặc định) | |
| Tắt "Allow GitHub Actions to create and approve pull requests" | |
| Chỉ cho chạy action của GitHub và action đã được xác minh, hoặc danh sách cho phép | |
| Fork PR từ người ngoài cần duyệt trước khi chạy workflow | |

CI không cần secret thật: cơ sở dữ liệu và Redis trong workflow là dịch vụ tạm, test dùng provider giả lập.

## 6. Báo cáo lỗ hổng riêng tư

| Cài đặt | Xong |
| --- | --- |
| Bật **Private vulnerability reporting** để link trong `SECURITY.md` hoạt động | |

## 7. Kiểm tra định kỳ

- Mỗi tháng: rà cảnh báo Dependabot và secret scanning còn mở, thành viên và quyền, deploy key và webhook.
- Mỗi lần có người rời dự án: gỡ quyền repo, xoay key mà người đó từng giữ (provider key, `AUTH_SECRET`, mật khẩu database của server).
