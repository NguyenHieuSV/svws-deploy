-- 177 — 🎙 Ghi âm cuộc họp dự án → chép lời → biên bản + phân tích + kế hoạch (anh Hiếu 04/12/2026).
-- Trang điện thoại /hop: ghi âm bằng micro điện thoại, cắt thành từng ĐOẠN ~5 phút gửi lên ngay (mất sóng không mất cả buổi).
-- Mỗi đoạn lưu kho tệp luu_tru (B2/R2), chạy nền chuyển giọng nói thành chữ (app/stt_gateway.py — OpenAI),
-- rồi Claude (ANTHROPIC_API_KEY) lập biên bản MOM, phân tích và kế hoạch thực hiện. Quyền dùng chung module du_an.
-- ☁ Drive (DRIVE_BIEN_BAN_FOLDER_ID): mỗi cuộc họp một thư mục — tệp ghi âm gộp cả buổi (mp3) + biên bản Google Docs, tự đồng bộ.

CREATE TABLE IF NOT EXISTS hop_cuoc_hop (
    id               BIGSERIAL PRIMARY KEY,
    ma               VARCHAR(80) NOT NULL UNIQUE,          -- <mã dự án>-MOM-001
    du_an_id         BIGINT REFERENCES du_an(id) ON DELETE SET NULL,
    ma_du_an         VARCHAR(40) NOT NULL,                 -- bản chụp; dự án chưa lập trên app vẫn ghi được
    ten_du_an        VARCHAR(200),
    so_thu_tu        INTEGER NOT NULL,
    tieu_de          VARCHAR(250),
    ngay             DATE,
    gio              VARCHAR(5),
    dia_diem         VARCHAR(250),
    chu_tri          VARCHAR(200),
    tp_khach_hang    TEXT,
    tp_svws          TEXT,
    ten_khach_hang   VARCHAR(200),
    trang_thai       VARCHAR(20) NOT NULL DEFAULT 'DANG_GHI', -- DANG_GHI | CHUYEN_CHU | SAN_SANG | DANG_PHAN_TICH | DA_PHAN_TICH
    noi_dung_sua     TEXT,                                  -- bản chép lời đã chỉnh tay (NULL = dùng ghép các đoạn)
    phan_tich        JSONB,                                 -- kết quả Claude: tóm tắt, nội dung, yêu cầu KH, quyết định…
    loi_phan_tich    TEXT,
    drive_file_id    VARCHAR(100),                          -- ☁ biên bản (Google Docs) trên Drive
    drive_thu_muc_id VARCHAR(100),                          -- ☁ thư mục riêng của cuộc họp: <gốc>/<mã DA>/<mã MOM - tiêu đề>
    drive_ghi_am_id  VARCHAR(100),                          -- ☁ tệp ghi âm GỘP cả buổi (mp3) trên Drive
    drive_ghi_am_doan INTEGER,                              -- số đoạn đã gộp vào tệp trên Drive (khác số đoạn hiện có → gộp lại)
    drive_loi        TEXT,
    drive_luc        TIMESTAMP,
    tao_boi          BIGINT REFERENCES nguoi_dung(id) ON DELETE SET NULL,
    tao_luc          TIMESTAMP,
    cap_nhat_luc     TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_hop_cuoc_hop_ngay ON hop_cuoc_hop (ngay);
CREATE UNIQUE INDEX IF NOT EXISTS ux_hop_cuoc_hop_stt ON hop_cuoc_hop (ma_du_an, so_thu_tu);

CREATE TABLE IF NOT EXISTS hop_doan_ghi (
    id               BIGSERIAL PRIMARY KEY,
    cuoc_hop_id      BIGINT NOT NULL REFERENCES hop_cuoc_hop(id) ON DELETE CASCADE,
    thu_tu           INTEGER NOT NULL,
    tep              VARCHAR(500) NOT NULL,                 -- tham chiếu luu_tru (r2:… hoặc đường dẫn đĩa)
    ten_tep          VARCHAR(200),
    mime             VARCHAR(80),
    kich_thuoc       BIGINT,
    thoi_luong_giay  INTEGER,
    trang_thai       VARCHAR(12) NOT NULL DEFAULT 'CHO',    -- CHO | DANG | XONG | LOI
    van_ban          TEXT,
    loi              TEXT,
    so_lan_thu       INTEGER NOT NULL DEFAULT 0,
    tao_luc          TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_hop_doan_ghi ON hop_doan_ghi (cuoc_hop_id, thu_tu);
CREATE INDEX IF NOT EXISTS ix_hop_doan_ghi_tt ON hop_doan_ghi (trang_thai);

CREATE TABLE IF NOT EXISTS hop_viec (
    id               BIGSERIAL PRIMARY KEY,
    ma_du_an         VARCHAR(40) NOT NULL,
    cuoc_hop_id      BIGINT REFERENCES hop_cuoc_hop(id) ON DELETE SET NULL,
    ma_bien_ban      VARCHAR(80),
    noi_dung         TEXT NOT NULL,
    ben              VARCHAR(20) NOT NULL DEFAULT 'SVWS',   -- SVWS | Khách hàng | Hai bên
    phu_trach        VARCHAR(200),
    han              DATE,
    uu_tien          VARCHAR(12) NOT NULL DEFAULT 'Trung bình',
    trang_thai       VARCHAR(20) NOT NULL DEFAULT 'Chưa làm', -- Chưa làm | Đang làm | Vướng | Hoàn thành
    ghi_chu          TEXT,
    can_cu           TEXT,                                  -- ý trích từ cuộc họp làm căn cứ
    tao_luc          TIMESTAMP,
    cap_nhat_luc     TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_hop_viec_da ON hop_viec (ma_du_an, trang_thai);
CREATE INDEX IF NOT EXISTS ix_hop_viec_ch ON hop_viec (cuoc_hop_id);
