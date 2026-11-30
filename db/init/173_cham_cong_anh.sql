-- 173 — ⏱ Chấm công theo tác vụ bằng ảnh (anh Hiếu 29/11/2026).
-- Nhân viên đăng nhập bằng tài khoản svws-app (không cần tài khoản Claude), chọn việc đã được giao (bảng giao_viec),
-- chụp ảnh lúc BẮT ĐẦU và KẾT THÚC. Giờ do MÁY CHỦ ghi (giờ VN) ngay khi nhận ảnh — không lấy đồng hồ điện thoại.
-- Mỗi dòng = một PHIÊN làm việc; một việc có thể nhiều phiên (làm nhiều ngày). Mỗi người chỉ có 1 phiên đang mở.
-- Tên việc / mã dự án chép lại vào phiên (bản chụp): xóa việc đã giao KHÔNG làm mất giờ công đã chấm.
CREATE TABLE IF NOT EXISTS cham_cong_anh (
    id               BIGSERIAL PRIMARY KEY,
    giao_viec_id     BIGINT REFERENCES giao_viec(id) ON DELETE SET NULL,
    nhan_vien_id     BIGINT NOT NULL REFERENCES nhan_vien(id) ON DELETE CASCADE,
    ten_cong_viec    VARCHAR(250) NOT NULL,
    ma_du_an         VARCHAR(40),
    bat_dau_luc      TIMESTAMP NOT NULL,          -- giờ VN (naive), máy chủ ghi
    anh_bat_dau      VARCHAR(500) NOT NULL,       -- tham chiếu luu_tru (r2:… hoặc đường dẫn đĩa)
    bd_vi_do         DOUBLE PRECISION,
    bd_kinh_do       DOUBLE PRECISION,
    bd_sai_so        INTEGER,                     -- mét
    bd_tuoi_anh      INTEGER,                     -- giây: lúc gửi − lúc chụp (theo chính điện thoại)
    ket_thuc_luc     TIMESTAMP,
    anh_ket_thuc     VARCHAR(500),
    kt_vi_do         DOUBLE PRECISION,
    kt_kinh_do       DOUBLE PRECISION,
    kt_sai_so        INTEGER,
    kt_tuoi_anh      INTEGER,
    drive_bd_id      VARCHAR(100),                -- ☁ bản sao trên Google Drive (file id) — NULL = chưa chép
    drive_kt_id      VARCHAR(100),
    ghi_chu          TEXT,
    tao_luc          TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_cham_cong_anh_nv ON cham_cong_anh (nhan_vien_id, bat_dau_luc);
CREATE INDEX IF NOT EXISTS ix_cham_cong_anh_gv ON cham_cong_anh (giao_viec_id);
CREATE INDEX IF NOT EXISTS ix_cham_cong_anh_ngay ON cham_cong_anh (bat_dau_luc);
-- chặn 2 phiên đang mở cùng lúc cho 1 người (bấm 2 lần / 2 máy)
CREATE UNIQUE INDEX IF NOT EXISTS ux_cham_cong_anh_mo ON cham_cong_anh (nhan_vien_id) WHERE ket_thuc_luc IS NULL;

-- Nhân viên TỰ ĐĂNG KÝ tài khoản ở trang /cham-cong (anh Hiếu 29/11/2026): họ tên, EMAIL, mật khẩu (băm bcrypt)…
-- Chờ CEO / Admin duyệt: duyệt → tạo nguoi_dung (vai trò CEO chọn) + gắn / tạo hồ sơ nhan_vien; từ chối → ghi lý do.
CREATE TABLE IF NOT EXISTS dang_ky_nhan_vien (
    id               BIGSERIAL PRIMARY KEY,
    ho_ten           VARCHAR(120) NOT NULL,
    email            VARCHAR(150) NOT NULL,
    mat_khau_hash    VARCHAR(255) NOT NULL,
    ma_nv            VARCHAR(20),
    chuc_danh        VARCHAR(120),
    so_dien_thoai    VARCHAR(20),
    trang_thai       VARCHAR(12) NOT NULL DEFAULT 'CHO_DUYET',   -- CHO_DUYET | DA_DUYET | TU_CHOI
    ly_do_tu_choi    VARCHAR(300),
    nguoi_dung_id    BIGINT REFERENCES nguoi_dung(id) ON DELETE SET NULL,
    nhan_vien_id     BIGINT REFERENCES nhan_vien(id) ON DELETE SET NULL,
    duyet_boi        BIGINT REFERENCES nguoi_dung(id) ON DELETE SET NULL,
    duyet_luc        TIMESTAMP,
    tao_luc          TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_dang_ky_nhan_vien_tt ON dang_ky_nhan_vien (trang_thai, tao_luc);
CREATE UNIQUE INDEX IF NOT EXISTS ux_dang_ky_nhan_vien_cho ON dang_ky_nhan_vien (lower(email)) WHERE trang_thai = 'CHO_DUYET';
