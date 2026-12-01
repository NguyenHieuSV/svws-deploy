-- 176 — 🧊 APP «TẠO 3D DESIGN» (/tao-3d, anh Hiếu 01/12/2026): nhập thông số → máy chủ lắp file 3D Design từ GÓI MẪU
--   (zip đóng từ engine kit bằng tools/dong_goi_mau.py) → lưu kho tệp + Google Drive (DRIVE_3D_DESIGN_FOLDER_ID / <mã TK>/).
--   tk3d_mau     : gói mẫu (tệp ở kho luu_tru — KHÔNG để trong repo công khai), bảng thông số SCHEMA đọc sẵn.
--   tk3d_lan_tao : mỗi lần tạo — thông số, kết quả AI đọc SOW, đường dẫn tệp, id Drive, lỗi.
-- Quyền module 'tao_3d': CEO / ADMIN QUAN_TRI (tải / sửa / ẩn gói mẫu); TP_DA THAO_TAC (tạo file); NV_DA XEM (xem lịch sử, tải file).
CREATE TABLE IF NOT EXISTS tk3d_mau (
    id            BIGSERIAL PRIMARY KEY,
    ma            VARCHAR(40)  NOT NULL UNIQUE,
    ten           VARCHAR(250) NOT NULL,
    mo_ta         TEXT,
    duong_dan     VARCHAR(500) NOT NULL,
    kich_thuoc    BIGINT NOT NULL DEFAULT 0,
    schema        JSONB,
    thay_chuoi    JSONB,
    meta          JSONB,
    phien_ban     INTEGER NOT NULL DEFAULT 1,
    hien          BOOLEAN NOT NULL DEFAULT TRUE,
    nguoi_tao     BIGINT REFERENCES nguoi_dung(id) ON DELETE SET NULL,
    tao_luc       TIMESTAMP NOT NULL DEFAULT now(),
    cap_nhat_luc  TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tk3d_lan_tao (
    id               BIGSERIAL PRIMARY KEY,
    mau_id           BIGINT REFERENCES tk3d_mau(id) ON DELETE SET NULL,
    mau_ma           VARCHAR(40),
    mau_phien_ban    INTEGER,
    ma_thiet_ke      VARCHAR(80) NOT NULL,
    rev              VARCHAR(8)  NOT NULL,
    du_an            VARCHAR(300),
    thong_so         JSONB,
    thay_chuoi       JSONB,
    dung_ai          BOOLEAN NOT NULL DEFAULT FALSE,
    sow_ten          VARCHAR(250),
    ai_ket_qua       JSONB,
    canh_bao         JSONB,
    trang_thai       VARCHAR(16) NOT NULL DEFAULT 'DANG_CHAY',          -- DANG_CHAY | XONG | LOI
    buoc             VARCHAR(200),
    duong_dan_html   VARCHAR(500),
    duong_dan_json   VARCHAR(500),
    kich_thuoc       BIGINT,
    drive_thu_muc_id VARCHAR(100),
    drive_html_id    VARCHAR(100),
    drive_json_id    VARCHAR(100),
    drive_ghi_chu_id VARCHAR(100),
    loi              TEXT,
    nguoi_tao        BIGINT REFERENCES nguoi_dung(id) ON DELETE SET NULL,
    tao_luc          TIMESTAMP NOT NULL DEFAULT now(),
    xong_luc         TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_tk3d_lan_ma  ON tk3d_lan_tao(ma_thiet_ke);
CREATE INDEX IF NOT EXISTS idx_tk3d_lan_luc ON tk3d_lan_tao(tao_luc DESC);

INSERT INTO phan_quyen (vai_tro_id, module, muc)
SELECT vt.id, 'tao_3d',
       CASE WHEN vt.ma IN ('CEO', 'ADMIN') THEN 'QUAN_TRI'::muc_quyen
            WHEN vt.ma = 'TP_DA' THEN 'THAO_TAC'::muc_quyen
            ELSE 'XEM'::muc_quyen END
FROM vai_tro vt
WHERE vt.ma IN ('CEO', 'ADMIN', 'TP_DA', 'NV_DA')
ON CONFLICT (vai_tro_id, module) DO NOTHING;
