-- 176: Nhân viên LÀM THEO CA (anh Hiếu 02/12/2026) — chấm công ảnh tính tăng ca theo SỐ GIỜ TRONG NGÀY:
--   thứ 2–7: tổng giờ các phiên bắt đầu trong ngày ≤ 8h = đủ công, không tăng ca; phần vượt 8h = tăng ca (OT_THUONG);
--   Chủ nhật / ngày lễ: như mọi người — cả ca là tăng ca CN / lễ. Người không làm theo ca giữ quy tắc 8:00–17:00 thứ 2–7.
ALTER TABLE nhan_vien ADD COLUMN IF NOT EXISTS lam_theo_ca BOOLEAN NOT NULL DEFAULT FALSE;

-- Ba người làm theo ca anh Hiếu nêu tên; so khớp họ tên bỏ khoảng trắng thừa, không phân biệt hoa/thường.
-- Không khớp (tên trong hồ sơ viết khác) → bật tay ở app /cham-cong › Quản lý › 👷 Nhân viên làm theo ca.
-- (so cả đúng nguyên tên lẫn chữ thường: collation "C" không hạ được chữ hoa có dấu như "Đ")
UPDATE nhan_vien SET lam_theo_ca = TRUE
 WHERE regexp_replace(btrim(ho_ten), '\s+', ' ', 'g') IN ('Trầm Bê Tô', 'Thạch Thanh', 'Đoàn Thanh Long')
    OR lower(regexp_replace(btrim(ho_ten), '\s+', ' ', 'g')) IN ('trầm bê tô', 'thạch thanh', 'đoàn thanh long');
