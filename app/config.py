from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg2://svws:svws@localhost:5432/svws"
    jwt_secret: str = "doi-secret-nay-trong-production"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 30 * 24 * 60   # 30 ngày — "ghi nhớ đăng nhập" trên trình duyệt

    # Lưu trữ tệp (PO/Hợp đồng). Prod: trỏ sang mount S3/MinIO.
    storage_dir: str = "./storage"
    # Email gateway: DEMO (ghi log) | SMTP. Prod: điền SMTP/SendGrid.
    email_provider: str = "DEMO"
    email_from: str = "sv-sales@watersolutions.company"
    email_from_ncc: str = "inf@watersolutions.company"   # 1 đầu mối mua hàng / NCC
    email_cc_bao_gia: str = "sv-hieu@watersolutions.company"  # CC tự động khi gửi báo giá
    cong_ty_ten: str = "CÔNG TY TNHH GPKT SÓNG VIỆT"
    cong_ty_slogan: str = "We Have Solutions"
    cong_ty_dia_chi: str = "Tầng 14, Toà nhà HM Town, 412 Nguyễn Thị Minh Khai, Phường Bàn Cờ, Thành phố Hồ Chí Minh, Việt Nam"
    cong_ty_tel: str = "(084) 937120039"
    cong_ty_email: str = "info@watersolutions.company"
    cong_ty_website: str = "watersolutions.company"
    pdf_font_path: str = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    pdf_font_bold_path: str = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    pdf_chu_ky_path: str = ""   # ảnh chữ ký/đóng dấu (tùy chọn)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_pass: str = ""
    # Cổng thư đến (thu thư phản hồi): DEMO | IMAP
    inbound_provider: str = "DEMO"
    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_pass: str = ""
    # Cổng AI phân loại thư: DEMO (luật) | ANTHROPIC
    ai_provider: str = "DEMO"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-sonnet-4-6"
    auto_tim_ncc: bool = False          # tự chạy AI Sourcing khi đề xuất được duyệt
    auto_cham_diem_ncc: bool = True     # tự chấm điểm NCC sau khi nhận đủ hàng
    web_search_tool: str = "web_search_20250305"  # công cụ tìm NCC mới trên web
    # Tự gửi email XÁC NHẬN ĐÃ NHẬN cho nhóm ý định an toàn (mặc định tắt; nội dung cố định, vẫn tạo việc cho người)
    auto_tra_loi: bool = False
    auto_tra_loi_ydinh: str = "QUAN_TAM,HOI_KY_THUAT,HEN_GAP"

    # ---- Google Chat (Work Reminder) ----
    # DEMO   : không gửi thật, chỉ ghi log (mặc định — an toàn)
    # APP    : Chat app + Service Account -> NHẮN RIÊNG từng người (cần Workspace admin)
    # WEBHOOK: đăng vào một Phòng chung qua Incoming Webhook (setup 5 phút)
    chat_provider: str = "DEMO"
    gchat_webhook_url: str = ""          # dùng cho chế độ WEBHOOK
    gchat_webhook_duyet_chi: str = ""    # webhook GROUP RIÊNG cho Duyệt chi Ngân Hàng (hạn chế người xem)
    gchat_webhook_bcvh: str = ""         # webhook nhóm "Coats Operation - Report" — nhắc BCVH thiếu dữ liệu 14h thứ Bảy
    gchat_webhook_quet_mail: str = ""    # webhook GROUP RIÊNG cho bản tin 📬 Tự quét thư hàng tuần (hóa đơn · báo giá · spec)
    gchat_webhook_purchasing: str = ""   # webhook nhóm "Purchasing Team" — báo mỗi ĐƠN MUA mới (PO · mã dự án · sản phẩm)
    po_bien_ln_toi_thieu: float = 15.0   # 📉 duyệt PO làm biên lợi nhuận nhóm mã < ngưỡng (%) → chỉ CEO duyệt
    ln_nhac_tuan: bool = True            # 📉 thứ Hai 8h (VN): bản kiểm soát lợi nhuận theo mã vào nhóm Duyệt chi
    qua_han_nhac_tuan: bool = True       # ⏰ thứ Hai 8h (VN): công nợ phải thu quá hạn → nhóm Duyệt chi; PO quá hẹn giao → nhóm Purchasing (app/nhac_qua_han.py)
    gchat_webhook_cong_no: str = ""      # (tùy chọn) webhook nhóm riêng nhận bản công nợ quá hạn; để trống → dùng nhóm Duyệt chi
    bao_cao_ceo_tuan: bool = True        # 📋 thứ Hai 8h (VN): tin tóm tắt BÁO CÁO TUẦN CEO (app/bao_cao_ceo.py)
    gchat_webhook_ceo: str = ""          # (tùy chọn) webhook nhóm riêng CEO nhận báo cáo tuần; để trống → nhóm Duyệt chi
    bg_bien_toi_thieu: float = 15.0      # 📉 duyệt báo giá: (tổng báo giá − tổng dự toán) / tổng báo giá < ngưỡng (%) → chỉ CEO
    bg_bien_goi_y: float = 20.0          # 💡 (cũ) biên gợi ý chung — nay dùng sàn theo nhóm bên dưới
    bg_bien_thiet_bi: float = 15.0       # 🔒 SÀN biên theo nhóm (anh Hiếu chốt 28/10/2026): nhân viên chỉnh ≥ sàn; CEO / Admin mới được dưới
    bg_bien_vat_tu: float = 25.0
    bg_bien_nhan_cong: float = 30.0
    bg_chi_phi_chung: float = 5.0        # % chi phí chung tính trên giá vốn trước khi tính biên
    bg_ap_dung_tu: str = "2026-10-28"    # 📋 báo giá tạo TRƯỚC ngày này và đã duyệt / đã gửi khách → miễn bắt buộc dự toán (gửi lại được)
    gchat_service_account: str = ""      # dùng cho chế độ APP: DÁN NGUYÊN nội dung file JSON key
    # ☁ Chấm công ảnh → chép lên Google Drive (app/drive_gateway.py). Trống thư mục = tắt.
    drive_cham_cong_folder_id: str = ""  # ID thư mục gốc «Chấm công» trong Shared Drive (phần cuối link thư mục)
    drive_service_account: str = ""      # JSON key Service Account cho Drive; trống → dùng GCHAT_SERVICE_ACCOUNT
    nhac_viec_gui_khi_tao: bool = True   # gửi ngay khi vừa đặt lời nhắc
    nhac_viec_ban_tin: bool = True       # bản tin tổng hợp đầu ngày
    nhac_viec_gio_ban_tin: int = 8       # giờ gửi bản tin (0-23, GIỜ VIỆT NAM)
    hdc_tu_tai: bool = True              # quét thư hóa đơn: tự tải file từ link / mã tra cứu của cổng HĐĐT (tắt: HDC_TU_TAI=0)
    bao_cao_nhac_tu_dong: bool = True    # sáng hôm sau nhắc người chưa hoàn thành báo cáo ngày (Working time & Report)
    bao_cao_nhac_gio: int = 9            # từ giờ này (GIỜ VIỆT NAM) mới nhắc
    bao_cao_tinh_tu: str = "2026-10-26"  # ngày bắt đầu áp dụng báo cáo ngày: trước ngày này KHÔNG tính thiếu / tỉ lệ / nhắc
    tien_do_lech_diem: int = 20          # ⏱ % tiến độ báo cáo thấp hơn % theo thời gian từ ngần này điểm → «chậm» (cảnh báo + nhắc)
    tien_do_nhac_tu_dong: bool = True    # mỗi sáng (từ bao_cao_nhac_gio, trừ CN) nhắc người nhận việc đang chậm tiến độ
    # 🔒 Khóa tài khoản khi KHÔNG PHẢN HỒI việc được giao (Work Reminder) — anh Hiếu 05/11/2026 (app/khoa_nhac_viec.py)
    nhac_viec_khoa_tu_dong: bool = True  # quét mỗi ngày từ bao_cao_nhac_gio: việc người khác giao vẫn «Chờ làm» quá hạn N ngày
    nhac_viec_khoa_sau_ngay: int = 2     # N ngày sau hạn không phản hồi → khóa tài khoản + KPI tháng = 0 + nhắn Chat
    nhac_viec_khoa_tu: str = "2026-11-05"  # ngày áp dụng: việc có hạn TRƯỚC ngày này tính N ngày từ ngày này (không khóa hồi tố)
    # 💾 Sao lưu CSDL hàng ngày lên kho tệp R2_* (app/sao_luu_service.py) — anh Hiếu 31/10/2026
    sao_luu_bat: bool = True
    sao_luu_gio: int = 2                 # từ giờ này (GIỜ VIỆT NAM) mỗi ngày một bản
    sao_luu_giu_ngay: int = 30           # giữ mọi bản trong N ngày gần nhất
    sao_luu_giu_thang: int = 12          # + bản đầu mỗi tháng trong N tháng
    # Máy chủ Render chạy giờ UTC nhưng người dùng nhập giờ Việt Nam, và cột
    # thoi_diem/han_hoan_thanh lưu giờ địa phương -> phải quy đổi khi so sánh.
    tz_offset_gio: int = 7               # UTC+7
    # 🎙 Ghi âm cuộc họp → biên bản (mig 177, app/stt_gateway.py + app/bien_ban_hop_service.py) — anh Hiếu 04/12/2026
    stt_provider: str = "OPENAI"         # OPENAI | DEMO (DEMO: không gọi mạng, trả lời giả để thử)
    openai_api_key: str = ""             # khóa OpenAI cho chuyển giọng nói thành chữ; trống → đoạn ghi báo «chưa cấu hình»
    stt_model: str = "gpt-transcribe"    # gpt-transcribe (khuyến nghị) | gpt-4o-transcribe | gpt-4o-mini-transcribe | whisper-1
    hop_doan_giay: int = 300             # điện thoại cắt mỗi đoạn ghi ~5 phút (tệp nhập sẵn được ffmpeg cắt theo mốc này)
    drive_bien_ban_folder_id: str = ""   # ☁ thư mục gốc «Biên bản họp» trong Shared Drive; trống = tắt nút Lưu Drive
    # 🔗 Tích hợp đọc dữ liệu (ProjectFlow AI gọi sang đọc vật tư–thiết bị theo mã dự án) — anh Hiếu 01/11/2026
    tich_hop_api_key: str = ""           # khóa chung; để trống = TẮT endpoint tích hợp (/tich-hop/*)


settings = Settings()
