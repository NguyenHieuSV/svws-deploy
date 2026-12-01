-- 174 — ⏱ Chấm công ảnh: kế hoạch & báo cáo TRONG NGÀY cho từng lần làm việc (anh Hiếu 01/12/2026).
-- Chụp BẮT ĐẦU: mục tiêu hoàn thành + giờ dự kiến từ… đến… · Chụp KẾT THÚC: % hoàn thành trong ngày + tự đánh giá.
-- Quản lý chấm sao 1–5 + nhận xét. Hôm sau làm tiếp = phiên mới, nhập mục tiêu / báo cáo mới.
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS muc_tieu          TEXT;
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS gio_du_kien_tu    VARCHAR(5);      -- 'HH:MM'
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS gio_du_kien_den   VARCHAR(5);
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS phan_tram         SMALLINT;        -- % hoàn thành mục tiêu trong ngày (0–100)
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS tu_danh_gia       TEXT;
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS ql_sao            SMALLINT;        -- quản lý chấm 1–5
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS ql_nhan_xet       TEXT;
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS ql_danh_gia_boi   BIGINT REFERENCES nguoi_dung(id) ON DELETE SET NULL;
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS ql_danh_gia_luc   TIMESTAMP;
