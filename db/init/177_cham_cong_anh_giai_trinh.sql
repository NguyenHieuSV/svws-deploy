-- 177: ⏱ ĐĂNG KÝ TĂNG CA (anh Hiếu 02/12 + 08/12/2026) — tăng ca CHỈ tính cho phiên «Đăng ký tăng ca»
--   (nêu nội dung công việc + ảnh bắt đầu + ảnh kết quả). Làm ngoài giờ mà không đăng ký → giờ làm chính,
--   app nhắn riêng NV yêu cầu báo cáo / giải trình, đánh dấu ⚠ để lưu ý.
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS la_tang_ca BOOLEAN NOT NULL DEFAULT FALSE;  -- phiên đăng ký tăng ca
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS noi_dung_tang_ca TEXT;                       -- nội dung làm khi tăng ca
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS giai_trinh TEXT;                 -- NV báo cáo / giải trình
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS giai_trinh_luc TIMESTAMP;
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS nhac_giai_trinh_luc TIMESTAMP;    -- đã nhắn yêu cầu giải trình
