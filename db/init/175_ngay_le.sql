-- 175 — 📅 Danh sách NGÀY LỄ (anh Hiếu 01/12/2026): làm việc ngày lễ → tăng ca loại OT_LE.
-- Dùng cho chấm công ảnh tự ghi tăng ca (app/cham_cong_anh_cong.py). CEO / Admin thêm / bớt ở /cham-cong › Quản lý.
-- Nạp sẵn ngày nghỉ lễ 2026 theo Đ112 BLLĐ 2019 + phương án Bộ Nội vụ cho doanh nghiệp; năm sau CEO bổ sung (Tết âm lịch).
CREATE TABLE IF NOT EXISTS ngay_le (
    ngay      DATE PRIMARY KEY,
    ten       VARCHAR(120) NOT NULL,
    tao_luc   TIMESTAMP
);
INSERT INTO ngay_le (ngay, ten) VALUES
    ('2026-01-01', 'Tết Dương lịch'),
    ('2026-02-16', 'Tết Nguyên đán (29 Tết)'),
    ('2026-02-17', 'Tết Nguyên đán (Mùng 1)'),
    ('2026-02-18', 'Tết Nguyên đán (Mùng 2)'),
    ('2026-02-19', 'Tết Nguyên đán (Mùng 3)'),
    ('2026-02-20', 'Tết Nguyên đán (Mùng 4)'),
    ('2026-04-26', 'Giỗ Tổ Hùng Vương'),
    ('2026-04-27', 'Nghỉ bù Giỗ Tổ Hùng Vương'),
    ('2026-04-30', 'Ngày Chiến thắng'),
    ('2026-05-01', 'Quốc tế Lao động'),
    ('2026-09-01', 'Quốc khánh (ngày liền kề)'),
    ('2026-09-02', 'Quốc khánh'),
    ('2026-11-24', 'Ngày Văn hóa Việt Nam'),
    ('2027-01-01', 'Tết Dương lịch')
ON CONFLICT (ngay) DO NOTHING;
