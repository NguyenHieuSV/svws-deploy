-- 177: Tăng ca KHÔNG đăng ký (anh Hiếu 02/12/2026) — làm ngoài khung giờ dự kiến đã khai lúc chụp bắt đầu:
--   phần đó chỉ tính 1/2 giờ tăng ca; app nhắn riêng NV yêu cầu báo cáo / giải trình, đánh dấu ⚠ để quản lý lưu ý.
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS giai_trinh TEXT;                 -- NV báo cáo / giải trình
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS giai_trinh_luc TIMESTAMP;
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS nhac_giai_trinh_luc TIMESTAMP;    -- đã nhắn yêu cầu giải trình
