"""Bộ hẹn giờ chạy nền — hiện chỉ phục vụ bản tin nhắc việc đầu ngày.

Chạy trong CHÍNH tiến trình web (một luồng nền), không cần thuê thêm dịch vụ.
An toàn khi khởi động lại vì mốc "đã gửi hôm nay" nằm trong CSDL
(bảng nhac_viec_ban_tin), không nằm trong bộ nhớ.
"""
import threading
import time
from datetime import datetime  # noqa: F401 (giữ cho tương thích)

from .config import settings
from .database import SessionLocal

_CHU_KY = 300          # 5 phút quét một lần
_luong: threading.Thread | None = None
_GIO_LAI_LO = ""       # mốc giờ đã chốt Lãi/Lỗ Record gần nhất
_TUAN_BCVH = ""        # tuần đã gửi nhắc Báo cáo vận hành (thứ Bảy 14h)
_THANG_SAO_KE = ""     # tháng đã kiểm tra nhắc tải sao kê (ngày 7 hàng tháng)
_NGAY_NHAC_TRN = ""    # ngày đã chạy nhắc thi Training (8h–17h VN, trừ Chủ nhật)
_NGAY_NHAC_BC = ""     # ngày đã chạy nhắc «chưa hoàn thành báo cáo ngày» (sáng hôm sau, giờ VN)
_NGAY_NHAC_TD = ""     # ngày đã chạy nhắc ⏳ việc chậm tiến độ so với thời gian (mốc bền: giao_viec.nhac_lech_ngay)
_NGAY_KHOA_NV = ""     # ngày đã quét 🔒 khóa tài khoản không phản hồi việc được giao (mốc bền: bảng nhac_viec_khoa)
_TUAN_LN = ""          # tuần đã gửi 📉 bản kiểm soát lợi nhuận theo mã (thứ Hai từ 8h VN; mốc bền nằm trong audit_log)
_TUAN_QH = ""          # tuần đã gửi ⏰ nhắc công nợ phải thu quá hạn + PO quá hẹn giao (thứ Hai từ 8h VN; mốc bền trong audit_log)
_TUAN_CEO = ""         # tuần đã gửi 📋 báo cáo tuần CEO (thứ Hai từ 8h VN; mốc bền trong audit_log «bao_cao_ceo»)


def _vong_lap():
    while True:
        try:
            from .nhac_viec_service import gio_hien_tai, gui_ban_tin_ngay
            gio = settings.nhac_viec_gio_ban_tin
            # so theo GIỜ VIỆT NAM, không phải giờ máy chủ (Render chạy UTC)
            if settings.nhac_viec_ban_tin and gio_hien_tai().hour == gio:
                db = SessionLocal()
                try:
                    kq = gui_ban_tin_ngay(db)
                    if kq.get("da_gui"):
                        print(f"[SCHEDULER] Bản tin nhắc việc: {kq}")
                finally:
                    db.close()
            # 📈 Lãi/Lỗ Record: chốt mỗi giờ — bản ghi hôm nay luôn là số mới nhất,
            # nhờ đó ngày cuối tháng luôn có record chốt tháng dù không ai mở app.
            global _GIO_LAI_LO
            gio_nay = gio_hien_tai().strftime("%Y-%m-%d %H")
            if gio_nay != _GIO_LAI_LO:
                _GIO_LAI_LO = gio_nay
                db = SessionLocal()
                try:
                    from .routers.tai_chinh import luu_lai_lo_hom_nay
                    luu_lai_lo_hom_nay(db)
                    db.commit()
                finally:
                    db.close()
            # 📋 Nhắc Báo cáo vận hành thiếu dữ liệu: 14h THỨ BẢY hàng tuần → group Google Chat
            global _TUAN_BCVH
            g2 = gio_hien_tai()
            tuan_nay = g2.strftime("%G-W%V")
            if g2.weekday() == 5 and g2.hour == 14 and _TUAN_BCVH != tuan_nay:
                _TUAN_BCVH = tuan_nay
                db = SessionLocal()
                try:
                    from .routers.cho_thue_ops import gui_nhac_bcvh_tuan
                    kq2 = gui_nhac_bcvh_tuan(db)
                    print(f"[SCHEDULER] Nhắc BCVH tuần: {kq2}")
                finally:
                    db.close()
            # 🧾 Nhắc tải SAO KÊ tháng trước: từ ngày 7 hàng tháng (8h VN) chưa thấy sao kê → nhắc nhóm Duyệt chi NH
            #    (1 lần/tháng — mốc đã nhắc nằm trong CSDL; app ngủ qua ngày 7 thì lần thức đầu tiên sau đó nhắc bù)
            global _THANG_SAO_KE
            g3 = gio_hien_tai()
            thang3 = g3.strftime("%Y-%m")
            if g3.day >= 7 and g3.hour >= 8 and _THANG_SAO_KE != thang3:
                _THANG_SAO_KE = thang3
                db = SessionLocal()
                try:
                    from .routers.tai_chinh import nhac_sao_ke_thang
                    kq3 = nhac_sao_ke_thang(db)
                    print(f"[SCHEDULER] Nhắc sao kê tháng: {kq3.get('thang')} → {kq3.get('da_gui')} {kq3.get('ly_do') or kq3.get('loi') or ''}")
                finally:
                    db.close()
            # 🎓 Nhắc nhân viên chưa thi / chưa đạt các bài Training BẮT BUỘC: mỗi ngày 1 lần trong 8h–17h (VN), trừ Chủ nhật.
            #    Nhịp nhắc từng người nằm trong bảng trn_nhac (nên khởi động lại không nhắn trùng).
            global _NGAY_NHAC_TRN
            g4 = gio_hien_tai()
            ngay4 = g4.strftime("%Y-%m-%d")
            if 8 <= g4.hour <= 17 and g4.weekday() != 6 and _NGAY_NHAC_TRN != ngay4:
                _NGAY_NHAC_TRN = ngay4
                db = SessionLocal()
                try:
                    from .routers.dao_tao import nhac_tu_dong_hang_ngay
                    kq4 = nhac_tu_dong_hang_ngay(db)
                    if kq4.get("da_gui") or kq4.get("loi"):
                        print(f"[SCHEDULER] 🎓 Nhắc thi Training: {kq4}")
                finally:
                    db.close()
            # 📝 Nhắc người CHƯA HOÀN THÀNH BÁO CÁO NGÀY hôm qua: mỗi ngày 1 lần từ bao_cao_nhac_gio (giờ VN).
            #    Mỗi (ngày, người) chỉ nhắc một lần — mốc nằm trong bảng bao_cao_nhac nên khởi động lại không nhắn trùng.
            global _NGAY_NHAC_BC
            g5 = gio_hien_tai()
            ngay5 = g5.strftime("%Y-%m-%d")
            if g5.hour >= settings.bao_cao_nhac_gio and _NGAY_NHAC_BC != ngay5:
                _NGAY_NHAC_BC = ngay5
                db = SessionLocal()
                try:
                    from .bao_cao_ngay_service import nhac_tu_dong_hang_ngay as _nhac_bc
                    kq5 = _nhac_bc(db)
                    if kq5.get("da_gui") or kq5.get("loi"):
                        print(f"[SCHEDULER] 📝 Nhắc báo cáo ngày: {kq5}")
                finally:
                    db.close()
            # ⏳ Nhắc việc CHẬM TIẾN ĐỘ so với thời gian (anh Hiếu 29/10/2026): mỗi ngày 1 lần từ bao_cao_nhac_gio, trừ Chủ nhật.
            #    Mỗi việc mỗi ngày một tin — mốc nằm ở giao_viec.nhac_lech_ngay nên khởi động lại không nhắn trùng.
            global _NGAY_NHAC_TD
            g5b = gio_hien_tai()
            ngay5b = g5b.strftime("%Y-%m-%d")
            if (settings.tien_do_nhac_tu_dong and g5b.hour >= settings.bao_cao_nhac_gio and g5b.weekday() != 6
                    and _NGAY_NHAC_TD != ngay5b):
                _NGAY_NHAC_TD = ngay5b
                db = SessionLocal()
                try:
                    from .tien_do_service import nhac_cham_tien_do as _nhac_td
                    kq5b = _nhac_td(db)
                    if kq5b.get("da_gui") or kq5b.get("loi"):
                        print(f"[SCHEDULER] ⏳ Nhắc chậm tiến độ: {kq5b}")
                finally:
                    db.close()
            # 🔒 KHÓA TÀI KHOẢN không phản hồi việc được giao quá N ngày sau hạn (anh Hiếu 05/11/2026): mỗi ngày 1 lần từ
            #    bao_cao_nhac_gio (giờ VN). Mốc bền: bảng nhac_viec_khoa (UNIQUE nhac_viec_id) → khởi động lại không khóa / nhắn trùng.
            global _NGAY_KHOA_NV
            g5c = gio_hien_tai()
            ngay5c = g5c.strftime("%Y-%m-%d")
            if settings.nhac_viec_khoa_tu_dong and g5c.hour >= settings.bao_cao_nhac_gio and _NGAY_KHOA_NV != ngay5c:
                _NGAY_KHOA_NV = ngay5c
                db = SessionLocal()
                try:
                    from .khoa_nhac_viec import khoa_khong_phan_hoi as _khoa_nv
                    kq5c = _khoa_nv(db)
                    if kq5c.get("so_viec") or kq5c.get("loi"):
                        print(f"[SCHEDULER] 🔒 Khóa không phản hồi việc được giao: {kq5c}")
                finally:
                    db.close()
            # 📉 Bản KIỂM SOÁT LỢI NHUẬN THEO MÃ: thứ Hai từ 8h (VN) → nhóm Duyệt chi, mỗi tuần một lần.
            #    Đã gửi trong tuần (audit_log NHAC_TUAN) thì thôi — khởi động lại máy chủ không gửi trùng.
            global _TUAN_LN
            g6 = gio_hien_tai()
            tuan6 = g6.strftime("%G-W%V")
            if settings.ln_nhac_tuan and g6.weekday() == 0 and g6.hour >= 8 and _TUAN_LN != tuan6:
                _TUAN_LN = tuan6
                db = SessionLocal()
                try:
                    from datetime import timedelta as _td
                    from .models import AuditLog as _AL
                    dau_tuan = (g6 - _td(hours=settings.tz_offset_gio)).replace(hour=0, minute=0, second=0, microsecond=0) - _td(days=1)
                    da = (db.query(_AL.id).filter(_AL.bang == "kiem_soat_ln", _AL.hanh_dong == "NHAC_TUAN",
                                                  _AL.thoi_gian >= dau_tuan).first())
                    if da is None:
                        from .kiem_soat_ln import gui_tuan
                        from .audit import ghi_audit as _ga
                        kq6 = gui_tuan(db)
                        _ga(db, None, "NHAC_TUAN", "kiem_soat_ln", None, moi={k: v for k, v in kq6.items() if k != "loi"})
                        db.commit()
                        print(f"[SCHEDULER] 📉 Kiểm soát lợi nhuận tuần: {kq6}")
                finally:
                    db.close()
            # ⏰ Nhắc QUÁ HẠN hàng tuần (01/11/2026): công nợ phải thu quá hạn → nhóm Duyệt chi · PO đã duyệt quá hẹn giao
            #    chưa nhận đủ → nhóm Purchasing Team. Thứ Hai từ 8h (VN), mỗi tuần một lần; mốc bền: audit_log «nhac_qua_han».
            global _TUAN_QH
            g7 = gio_hien_tai()
            tuan7 = g7.strftime("%G-W%V")
            if settings.qua_han_nhac_tuan and g7.weekday() == 0 and g7.hour >= 8 and _TUAN_QH != tuan7:
                _TUAN_QH = tuan7
                db = SessionLocal()
                try:
                    from datetime import timedelta as _td7
                    from .models import AuditLog as _AL7
                    dau_tuan7 = (g7 - _td7(hours=settings.tz_offset_gio)).replace(hour=0, minute=0, second=0, microsecond=0) - _td7(days=1)
                    da7 = (db.query(_AL7.id).filter(_AL7.bang == "nhac_qua_han", _AL7.hanh_dong == "NHAC_TUAN",
                                                    _AL7.thoi_gian >= dau_tuan7).first())
                    if da7 is None:
                        from .nhac_qua_han import gui_tuan as _qh_gui
                        from .audit import ghi_audit as _ga7
                        kq7b = _qh_gui(db)
                        _ga7(db, None, "NHAC_TUAN", "nhac_qua_han", None, moi={k: v for k, v in kq7b.items() if k != "loi"})
                        db.commit()
                        print(f"[SCHEDULER] ⏰ Nhắc quá hạn tuần: {kq7b}")
                finally:
                    db.close()
            # 📋 BÁO CÁO TUẦN CEO (04/11/2026): tóm tắt 12 chỉ số + việc cần quyết → nhóm CEO (hoặc Duyệt chi). Thứ Hai từ 8h (VN),
            #    mỗi tuần một lần; mốc bền: audit_log «bao_cao_ceo» / TUAN. Chạy SAU ba tin chi tiết để CEO đọc tóm tắt cuối cùng.
            global _TUAN_CEO
            g8 = gio_hien_tai()
            tuan8 = g8.strftime("%G-W%V")
            if settings.bao_cao_ceo_tuan and g8.weekday() == 0 and g8.hour >= 8 and _TUAN_CEO != tuan8:
                _TUAN_CEO = tuan8
                db = SessionLocal()
                try:
                    from datetime import timedelta as _td8
                    from .models import AuditLog as _AL8
                    dau_tuan8 = (g8 - _td8(hours=settings.tz_offset_gio)).replace(hour=0, minute=0, second=0, microsecond=0) - _td8(days=1)
                    da8 = (db.query(_AL8.id).filter(_AL8.bang == "bao_cao_ceo", _AL8.hanh_dong == "TUAN",
                                                    _AL8.thoi_gian >= dau_tuan8).first())
                    if da8 is None:
                        from .bao_cao_ceo import gui_tuan as _ceo_gui
                        from .audit import ghi_audit as _ga8
                        kq8 = _ceo_gui(db)
                        _ga8(db, None, "TUAN", "bao_cao_ceo", None, moi={k: v for k, v in kq8.items() if k != "loi"})
                        db.commit()
                        print(f"[SCHEDULER] 📋 Báo cáo tuần CEO: {kq8}")
                finally:
                    db.close()
            # ⏰ Chấm công ảnh: phiên quá giờ dự kiến xong 30' chưa có ảnh kết thúc → nhắn riêng NV (anh Hiếu 04/12/2026)
            db = SessionLocal()
            try:
                from .nhac_cham_cong_anh import nhac_chua_ket_thuc
                kq_kt = nhac_chua_ket_thuc(db, gio_hien_tai())
                if kq_kt.get("da_gui") or kq_kt.get("loi"):
                    print(f"[SCHEDULER] ⏰ Nhắc chưa có ảnh kết thúc: {kq_kt}")
            except Exception as e:                 # noqa: BLE001 — không chặn các việc nền khác
                print(f"[SCHEDULER] ⏰ Nhắc ảnh kết thúc lỗi: {type(e).__name__}: {e}")
            finally:
                db.close()
            # 💾 SAO LƯU CSDL hàng ngày lên kho tệp (anh Hiếu 31/10/2026): từ sao_luu_gio (VN) mỗi ngày MỘT bản thành công;
            #    mốc nằm trong bảng sao_luu_log nên khởi động lại không chạy trùng; dọn bản cũ theo sao_luu_giu_ngay / giu_thang.
            db = SessionLocal()
            try:
                from .sao_luu_service import den_han as _sl_den_han, tao_ban_sao as _sl_tao
                if _sl_den_han(db, gio_hien_tai()):
                    kq7 = _sl_tao(db, "TU_DONG")
                    print(f"[SCHEDULER] 💾 Sao lưu CSDL: {kq7.get('trang_thai')} {kq7.get('ten_file')} "
                          f"{kq7.get('so_bang')} bảng {kq7.get('so_dong')} dòng {kq7.get('kich_thuoc')} bytes {kq7.get('loi') or ''}")
            finally:
                db.close()
            # 📬 Tự quét thư hàng tuần — «đến hạn thì chạy»: mốc thứ+giờ (VN) lưu trong CSDL; app ngủ qua giờ hẹn
            # thì lần thức đầu tiên trong tuần chạy bù. Chạy ở luồng riêng (AI đọc thư mất vài phút).
            db = SessionLocal()
            try:
                from .quet_mail_service import den_han, chay_nen
                ok_qm, _c, _moc = den_han(db, gio_hien_tai())
            finally:
                db.close()
            if ok_qm:
                print("[SCHEDULER] 📬 Quét thư tuần: đến hạn → chạy")
                chay_nen("LICH")
        except Exception as e:                     # không bao giờ để luồng nền chết
            print(f"[SCHEDULER] Lỗi bỏ qua: {type(e).__name__}: {e}")
        time.sleep(_CHU_KY)


def khoi_dong():
    """Gọi một lần lúc app khởi động."""
    global _luong
    if _luong is not None and _luong.is_alive():
        return
    _luong = threading.Thread(target=_vong_lap, name="svws-scheduler", daemon=True)
    _luong.start()
    print(f"[SCHEDULER] Đã bật — bản tin nhắc việc lúc {settings.nhac_viec_gio_ban_tin}h")
