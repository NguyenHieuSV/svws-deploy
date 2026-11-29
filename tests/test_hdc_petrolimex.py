"""
⛽ Thư «Thông báo phát hành <công ty>» của Petrolimex (29/11/2026): tiêu đề KHÔNG có chữ «hóa đơn», thân chỉ có mẫu số · ký
hiệu · số hóa đơn · mã tra cứu (có dấu «*» ở cuối) · link trang chủ cổng tra cứu — không tiền, không ngày, không file.
Trước đây 15 thư tháng 10–11/2026 bị luồng quét bỏ qua. Nay: đọc theo nhãn (không AI), vào hàng chờ với tiền 0 đ để kế toán
tra cứu bằng mã rồi 📎 AI đọc file. Số liệu trong test là số giả.
"""
from datetime import timedelta

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import hddt_doc_nhan as hn
from app import inbound_gateway as ig
from app import models as m
from app.nhac_viec_service import gio_hien_tai
from app.routers import ke_toan_quy as kq

TD_PLX = "Thông báo phát hành CÔNG TY TNHH MTV PETROLIMEX ĐỒNG NAI"
THAN_PLX = """Kính gửi Quý khách hàng!
Xin trân trọng cảm ơn Quý khách hàng đã tin dùng sản phẩm và dịch vụ của PETROLIMEX. Chúng tôi xin thông báo đơn vị CÔNG TY TNHH MTV PETROLIMEX ĐỒNG NAI đã phát hành $invName điện tử cho quý khách. Thông tin chi tiết CÔNG TY TNHH MTV PETROLIMEX ĐỒNG NAI phát hành:
Mẫu số: 1/002
Ký hiệu: K26TAA
Số hóa đơn: 00812345
Mã tra cứu: ABCDMDQ6F*
Quý khách vui lòng truy cập địa chỉ website portal link (https://hoadon.petrolimex.com.vn) để tra cứu $invName của mình.
Chú ý: Đây là mail tự động từ hệ thống. Quý khách vui lòng không trả lời mail.
Trân trọng cảm ơn."""


def test_doc_nhan_thu_petrolimex():
    n = hn.doc_nhan(TD_PLX, THAN_PLX)
    assert n["ncc_ten"] == "CÔNG TY TNHH MTV PETROLIMEX ĐỒNG NAI" and n["ncc_mst"] is None
    assert (n["ky_hieu"], n["so_hoa_don"], n["ma_tra_cuu"]) == ("K26TAA", "812345", "ABCDMDQ6F*")     # giữ dấu «*» của mã
    assert n["link_tra_cuu"] == "https://hoadon.petrolimex.com.vn"                                    # trang chủ CỔNG TRA CỨU → giữ
    assert n["so_tien"] is None and n["ngay"] is None and n["du"] is False and n["thong_bao"] is True
    # trang chủ thường (không phải tên miền tra cứu) vẫn bị bỏ; link sâu vẫn được ưu tiên hơn trang chủ cổng tra cứu
    assert hn.link_tra_cuu("xem https://easyinvoice.vn/ và https://petrolimex.com.vn") is None
    assert hn.link_tra_cuu("https://hoadon.petrolimex.com.vn rồi https://abc.vn/tra-cuu?ma=1") == "https://abc.vn/tra-cuu?ma=1"
    # thư có tiền thì KHÔNG phải «chỉ báo phát hành» (để AI / nhãn tiền xử lý như cũ)
    co_tien = THAN_PLX.replace("Mã tra cứu:", "Thành tiền hàng 1.250.000 theo bảng kê\nMã tra cứu:")
    assert hn.doc_nhan(TD_PLX, co_tien)["thong_bao"] is False
    # mã không có «*» giữ nguyên như trước
    assert hn.doc_nhan("Hóa đơn 5", "Ký hiệu: 1C26TAA\nSố hóa đơn: 5\nMã tra cứu: aBc_9Zx7Q\n")["ma_tra_cuu"] == "aBc_9Zx7Q"


def test_tieu_de_la_thu_hoa_don():
    f = kq._hdc_tieu_de_la_hd
    assert f("Hóa đơn điện tử số 12") and f("Invoice 2026-11") and f(TD_PLX, THAN_PLX)
    assert not f(TD_PLX, "")                                              # «phát hành» mà thân không có nhãn hóa đơn
    assert not f("Thông báo phát hành phiên bản mới", "Bản 3.2 có thêm tính năng. Mã tra cứu đơn hàng xem trong app.")
    assert not f("Chào hỏi", THAN_PLX)                                    # tiêu đề lạ thì không xét thân
    thu = {"hop": "Hộp thư đến", "tu_dong": [], "tu_email": "Petrolimex@Petrolimex.com.vn", "tieu_de": TD_PLX, "noi_dung": THAN_PLX}
    assert kq._hdc_vi_sao_chua_doc(thu, set(), set(), "watersolutions.company") == []      # công cụ tìm thư: nay đủ điều kiện đọc


TABLES = (m.VaiTro, m.NguoiDung, m.PhanQuyen, m.AuditLog, m.NhaCungCap, m.CtNccEmail, m.DonMua, m.KtHoaDonCho,
          m.KtHdGuiKhach, m.ViecNen, m.LichQuetMail)


class _HopThu:
    ten = "GIA"

    def __init__(self, thu):
        self.thu = thu

    def lay_thu(self, tu_ngay=None, den_ngay=None, bao=None, bo_qua_mid=None):
        return [dict(t) for t in self.thu]


@pytest.fixture()
def moi_truong():
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    for t in TABLES:
        t.__table__.create(eng)
    SL = sessionmaker(eng, autoflush=False, expire_on_commit=False)
    n = {}

    @event.listens_for(SL, "before_flush")
    def _ids(sess, _c, _i):
        for o in sess.new:
            if getattr(o, "id", None) is None:
                n[type(o)] = n.get(type(o), 0) + 1
                o.id = n[type(o)]

    s = SL()
    s.add(m.VaiTro(ma="KTT", ten="Kế toán trưởng")); s.flush()
    nd = m.NguoiDung(email="kt@svws.vn", mat_khau_hash="x", vai_tro_id=1, trang_thai="HOAT_DONG")
    s.add(nd)
    s.add(m.NhaCungCap(ten="Cơ khí Đồng Nai", ma_so_thue="3703058418", email="kt@cokhidongnai.vn"))   # tên có «Đồng Nai»: không được khớp nhầm
    s.commit()
    yield s, nd
    s.close()


def test_quet_thu_petrolimex_vao_hang_cho_khong_can_ai(moi_truong, monkeypatch):
    import app.ai_gateway as ag
    s, nd = moi_truong

    def _cam_ai(*a, **kw):
        raise AssertionError("thư chỉ báo phát hành phải đọc theo nhãn, không gọi AI")
    monkeypatch.setattr(ag, "doc_hoa_don_email", _cam_ai)
    plx = {"tu_email": "Petrolimex@Petrolimex.com.vn", "tieu_de": TD_PLX, "noi_dung": THAN_PLX, "message_id": "<plx-1@petrolimex>",
           "dinh_kem": []}
    plx2 = dict(plx, message_id="<plx-2@petrolimex>", tieu_de="Thông báo phát hành CÔNG TY TNHH MTV PETROLIMEX SÀI GÒN",
                noi_dung=THAN_PLX.replace("ĐỒNG NAI", "SÀI GÒN").replace("K26TAA", "K26TAN").replace("00812345", "00998877")
                .replace("ABCDMDQ6F*", "ZYXWVUT9A*"))
    khac = {"tu_email": "ai@do.vn", "tieu_de": "Thông báo phát hành phiên bản mới", "noi_dung": "Bản 3.2.", "message_id": "<k@do.vn>",
            "dinh_kem": []}
    monkeypatch.setattr(ig, "lay_inbound_provider", lambda: _HopThu([plx, plx2, khac]))
    moc = (gio_hien_tai() - timedelta(days=60)).date()
    k = kq.hdc_quet_lo(s, nd, moc)
    assert (k["da_them"], k["doc_nhan"], k["ai"], k["khong_khop"], k["tu_tai"]) == (2, 2, 0, 1, 0)
    r = s.query(m.KtHoaDonCho).filter_by(message_id="<plx-1@petrolimex>").one()
    assert r.ncc_ten == "CÔNG TY TNHH MTV PETROLIMEX ĐỒNG NAI" and r.so_hoa_don == "812345" and r.ky_hieu == "K26TAA"
    assert r.ma_tra_cuu == "ABCDMDQ6F*" and r.link_tra_cuu == "https://hoadon.petrolimex.com.vn"
    assert r.trang_thai == "CHO_XAC_NHAN" and int(r.tong_tien) == 0 and r.nguon_doc == "NHAN" and r.ngay_hd is None
    assert r.nha_cung_cap_id is None                                      # chưa có hồ sơ NCC Petrolimex → để kế toán tạo, không khớp bừa
    assert kq._hdc_cong_tai(r) is None and kq._hdc_can_tu_tai(r) is False and r.tai_tt is None       # cổng cần mã xác minh → không tự tải
    r2 = s.query(m.KtHoaDonCho).filter_by(message_id="<plx-2@petrolimex>").one()
    assert (r2.ncc_ten, r2.so_hoa_don, r2.ky_hieu, r2.ma_tra_cuu) == ("CÔNG TY TNHH MTV PETROLIMEX SÀI GÒN", "998877", "K26TAN", "ZYXWVUT9A*")
    k2 = kq.hdc_quet_lo(s, nd, moc)                                       # quét lại: không thêm dòng trùng
    assert k2["da_them"] == 0 and s.query(m.KtHoaDonCho).count() == 2
