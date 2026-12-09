/**
 * F02-05: lệnh curl mẫu dùng key giả `sample_key`. Ngay sau khi tạo key, dashboard điền key thật vào lệnh mẫu
 * để Engineer chạy thử request đầu tiên. Thay thế chỉ diễn ra trong trình duyệt, không gửi key đi đâu.
 */
export function curlWithKey(sampleCurl: string, sampleKey: string, key: string): string {
  if (!sampleKey || !sampleCurl.includes(sampleKey)) return sampleCurl;
  return sampleCurl.split(sampleKey).join(key);
}
