"""
⏱ Chấm công theo tác vụ bằng ảnh (mig 173): giờ do máy chủ chốt, 1 phiên mở / người, chỉ việc giao cho mình,
quyền xem ảnh / bảng chấm công, hủy phiên, đóng dấu ảnh. Không cần PostgreSQL (SQLite) — ảnh lưu thư mục tạm.
"""
import asyncio
import io
from types import SimpleNamespace
from datetime import date, datetime

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app import models as m
from app.routers import cham_cong_anh as cc

PIL = pytest.importorskip("PIL.Image")


def _jpeg(w=640, h=480) -> bytes:
    buf = io.BytesIO()
    PIL.new("RGB", (w, h), (40, 120, 160)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture()
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(cc, "ghi_audit", lambda *a, **k: None)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    for k in ("R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"):
        monkeypatch.delenv(k, raising=False)
    eng = create_engine("sqlite://")
    for t in (m.VaiTro, m.NguoiDung, m.NhanVien, m.GiaoViec, m.ChamCongAnh, m.ChamCong, m.NgayNghiOt, m.NgayLe):
        t.__table__.create(eng)
    s = sessionmaker(eng)()
    n = {}

    @event.listens_for(s, "before_flush")
    def _ids(sess, _c, _i):
        for o in sess.new:
            if getattr(o, "id", None) is None:
                n[type(o)] = n.get(type(o), 0) + 1
                o.id = n[type(o)]

    s.add(m.VaiTro(ma="NV_DA", ten="NV Dự án")); s.add(m.VaiTro(ma="CEO", ten="Giám đốc")); s.flush()
    s.add(m.NguoiDung(email="an@x.vn", mat_khau_hash="x", vai_tro_id=1, trang_thai="HOAT_DONG"))
    s.add(m.NguoiDung(email="binh@x.vn", mat_khau_hash="x", vai_tro_id=1, trang_thai="HOAT_DONG"))
    s.add(m.NguoiDung(email="ceo@x.vn", mat_khau_hash="x", vai_tro_id=2, trang_thai="HOAT_DONG")); s.flush()
    s.add(m.NhanVien(ma="NV01", ho_ten="Nguyễn Văn An", trang_thai="DANG_LAM", nguoi_dung_id=1))
    s.add(m.NhanVien(ma="NV02", ho_ten="Bình", trang_thai="DANG_LAM", nguoi_dung_id=2)); s.flush()
    s.add(m.GiaoViec(nhan_vien_id=1, email="an@x.vn", ten_cong_viec="Lắp bơm định lượng", ma_du_an="COA-25"))
    s.add(m.GiaoViec(nhan_vien_id=1, email="an@x.vn", ten_cong_viec="Đi ống PVC"))
    s.add(m.GiaoViec(nhan_vien_id=2, email="binh@x.vn", ten_cong_viec="Việc của Bình"))
    s.commit()
    monkeypatch.setattr(cc, "muc_cua", lambda db_, vt, mod: "KHONG")
    gio = {"t": datetime(2026, 11, 30, 8, 0, 5)}
    monkeypatch.setattr(cc, "gio_hien_tai", lambda: gio["t"])
    s.gio = gio
    return s


def _up():
    return UploadFile(file=io.BytesIO(_jpeg()), filename="anh.jpg", headers={"content-type": "image/jpeg"})


def _bd(db, gv_id, nd, tuoi="3", vi_do="10.77", kinh_do="106.69", sai_so="12",
        muc_tieu="Lắp xong 2 bơm định lượng", gio_tu="08:00", gio_den="17:00"):
    return asyncio.run(cc.bat_dau(giao_viec_id=gv_id, anh=_up(), tuoi_anh=tuoi, vi_do=vi_do, kinh_do=kinh_do,
                                  sai_so=sai_so, ghi_chu=None, muc_tieu=muc_tieu, gio_tu=gio_tu, gio_den=gio_den,
                                  db=db, nd=nd))


def _kt(db, cc_id, nd, tuoi="2", phan_tram="80", tu_danh_gia="Còn 1 bơm chờ vật tư"):
    return asyncio.run(cc.ket_thuc(cc_id, anh=_up(), tuoi_anh=tuoi, vi_do=None, kinh_do=None, sai_so=None,
                                   ghi_chu="xong", phan_tram=phan_tram, tu_danh_gia=tu_danh_gia, db=db, nd=nd))


def test_bat_dau_ket_thuc_theo_gio_may_chu(db):
    an = db.get(m.NguoiDung, 1)
    r = _bd(db, 1, an)
    assert r["bat_dau_luc"] == "2026-11-30T08:00:05" and r["gps_bat_dau"]["sai_so"] == 12 and r["canh_bao"] == []
    me = cc.cua_toi(db, nd=an)
    assert me["dang_mo"]["id"] == r["id"] and len(me["viec"]) == 2       # chỉ 2 việc của An
    db.gio["t"] = datetime(2026, 11, 30, 10, 15, 40)
    k = _kt(db, r["id"], an)
    assert k["ket_thuc_luc"] == "2026-11-30T10:15:40" and k["so_phut"] == 136
    assert k["canh_bao"] == ["Không có GPS lúc kết thúc"]
    me = cc.cua_toi(db, nd=an)
    assert me["dang_mo"] is None and next(v for v in me["viec"] if v["id"] == 1)["tong_phut"] == 136
    with pytest.raises(HTTPException) as e:                              # kết thúc 2 lần
        _kt(db, r["id"], an)
    assert e.value.status_code == 409


def test_chan_viec_nguoi_khac_va_hai_phien_mo(db):
    an = db.get(m.NguoiDung, 1)
    with pytest.raises(HTTPException) as e:                              # việc giao cho Bình
        _bd(db, 3, an)
    assert e.value.status_code == 404
    _bd(db, 1, an)
    with pytest.raises(HTTPException) as e:                              # đang mở việc 1 → không mở việc 2
        _bd(db, 2, an)
    assert e.value.status_code == 409 and "Lắp bơm" in e.value.detail


def test_anh_cu_bi_canh_bao(db):
    r = _bd(db, 1, db.get(m.NguoiDung, 1), tuoi="1800", vi_do=None, kinh_do=None, sai_so=None)
    assert "Ảnh bắt đầu chụp trước khi gửi 30 phút" in r["canh_bao"] and "Không có GPS lúc bắt đầu" in r["canh_bao"]


def test_quyen_xem_anh_bang_cong_va_huy(db):
    an, binh, ceo = (db.get(m.NguoiDung, i) for i in (1, 2, 3))
    r = _bd(db, 1, an)
    assert cc.xem_anh(r["id"], "bat-dau", db, nd=an).status_code == 200
    assert cc.xem_anh(r["id"], "bat-dau", db, nd=ceo).status_code == 200
    with pytest.raises(HTTPException) as e:
        cc.xem_anh(r["id"], "bat-dau", db, nd=binh)
    assert e.value.status_code == 403
    with pytest.raises(HTTPException):
        cc.danh_sach(None, None, None, db, nd=binh)
    ds = cc.danh_sach("2026-11-01", "2026-11-30", None, db, nd=ceo)
    assert ds["so_phien"] == 1 and ds["tong"][0]["dang_mo"] == 1
    assert cc.xuat_excel("2026-11-01", "2026-11-30", None, db, nd=ceo).media_type.endswith("sheet")
    with pytest.raises(HTTPException):
        cc.huy_phien(r["id"], db, nd=an)
    cc.huy_phien(r["id"], db, nd=ceo)
    assert db.query(m.ChamCongAnh).count() == 0


def test_xoa_viec_giu_gio_cong(db):
    an = db.get(m.NguoiDung, 1)
    r = _bd(db, 1, an)
    db.delete(db.get(m.GiaoViec, 1)); db.commit()
    p = db.get(m.ChamCongAnh, r["id"])
    assert p is not None and p.ten_cong_viec == "Lắp bơm định lượng"


def test_dong_dau_anh():
    from app.dong_dau_anh import dong_dau
    out = dong_dau(_jpeg(3000, 2000), ["BẮT ĐẦU  30/11/2026 08:00:05 (GMT+7)", "Nguyễn Văn An — Lắp bơm", "SVWS"])
    im = PIL.open(io.BytesIO(out))
    assert im.format == "JPEG" and max(im.size) == 1600
    with pytest.raises(ValueError):
        dong_dau(b"khong-phai-anh", ["x"])


def test_nhan_vien_tu_nhap_viec(db, monkeypatch):
    from app.models import BaoCaoNgay
    BaoCaoNgay.__table__.create(db.get_bind())
    an, binh, ceo = (db.get(m.NguoiDung, i) for i in (1, 2, 3))
    v = cc.tu_nhap_viec(cc.ViecTuNhapVao(ten_cong_viec="  Đấu điện tủ bơm ", ma_du_an="coa-25"), db, nd=an)
    assert v["tu_nhap"] and v["ma_du_an"] == "COA-25" and v["bat_dau"] == "2026-11-30" and v["ket_thuc"] is None
    me = cc.cua_toi(db, nd=an)
    tn = next(x for x in me["viec"] if x["id"] == v["id"])
    assert tn["tu_nhap"] and not next(x for x in me["viec"] if x["id"] == 1)["tu_nhap"]
    with pytest.raises(HTTPException):                                   # thiếu tên / ngày ngược
        cc.tu_nhap_viec(cc.ViecTuNhapVao(ten_cong_viec=" "), db, nd=an)
    with pytest.raises(HTTPException):
        cc.tu_nhap_viec(cc.ViecTuNhapVao(ten_cong_viec="x", bat_dau="2026-12-05", ket_thuc="2026-12-01"), db, nd=an)
    with pytest.raises(HTTPException) as e:                              # Bình không xóa được việc của An
        cc.xoa_viec_tu_nhap(v["id"], db, nd=binh)
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:                              # việc CEO giao: không xóa ở đây
        cc.xoa_viec_tu_nhap(1, db, nd=an)
    assert e.value.status_code == 404
    r = _bd(db, v["id"], an)                                             # chấm công như việc được giao
    assert r["tu_nhap"] is True
    ds = cc.danh_sach("2026-11-01", "2026-11-30", None, db, nd=ceo)
    assert ds["phien"][0]["tu_nhap"] is True
    with pytest.raises(HTTPException) as e:                              # đã có giờ công → không xóa
        cc.xoa_viec_tu_nhap(v["id"], db, nd=an)
    assert e.value.status_code == 409
    v2 = cc.tu_nhap_viec(cc.ViecTuNhapVao(ten_cong_viec="Nhập nhầm"), db, nd=an)
    assert cc.xoa_viec_tu_nhap(v2["id"], db, nd=an) == {"ok": True}
    assert db.get(m.GiaoViec, v2["id"]) is None


def test_nhan_vien_tu_dang_ky_cho_duyet(db):
    from app.security import kiem_mat_khau
    m.DangKyNhanVien.__table__.create(db.get_bind())
    an, ceo = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 3)
    V = cc.DangKyVao
    for sai in (V(ho_ten="C", email="cuong@x.vn", mat_khau="123456"),            # tên quá ngắn
                V(ho_ten="Cường", email="khong-email", mat_khau="123456"),       # email sai
                V(ho_ten="Cường", email="cuong@x.vn", mat_khau="123")):          # mật khẩu ngắn
        with pytest.raises(HTTPException):
            cc.dang_ky(sai, db)
    with pytest.raises(HTTPException) as e:                                      # email đã có tài khoản
        cc.dang_ky(V(ho_ten="An 2", email="AN@x.vn", mat_khau="123456"), db)
    assert e.value.status_code == 409
    assert cc.dang_ky(V(ho_ten="Lê  Văn   Cường", email=" Cuong@X.vn ", mat_khau="matkhau9", ma_nv="nv03",
                         chuc_danh="KTV thi công", so_dien_thoai="0901 234 567"), db) == {"ok": True}
    with pytest.raises(HTTPException) as e:                                      # gửi lại khi đang chờ
        cc.dang_ky(V(ho_ten="Cường", email="cuong@x.vn", mat_khau="123456"), db)
    assert e.value.status_code == 409
    assert cc.dang_ky(V(ho_ten="Bot", email="bot@x.vn", mat_khau="123456", website="http://spam"), db) == {"ok": True}
    assert db.query(m.DangKyNhanVien).count() == 1                               # bot bị bỏ qua lặng lẽ
    r = db.query(m.DangKyNhanVien).one()
    assert (r.ho_ten, r.email, r.ma_nv, r.so_dien_thoai) == ("Lê Văn Cường", "cuong@x.vn", "NV03", "0901234567")
    assert r.mat_khau_hash != "matkhau9" and kiem_mat_khau("matkhau9", r.mat_khau_hash)
    with pytest.raises(HTTPException):                                           # nhân viên thường không duyệt được
        cc.ds_dang_ky(db, nd=an)
    ds = cc.ds_dang_ky(db, nd=ceo)
    assert len(ds["cho_duyet"]) == 1 and all(v["ma"] != "CEO" for v in ds["vai_tro"])
    with pytest.raises(HTTPException):                                           # không cấp CEO
        cc.duyet_dang_ky(r.id, cc.DuyetDangKyVao(vai_tro="CEO"), db, nd=ceo)
    out = cc.duyet_dang_ky(r.id, cc.DuyetDangKyVao(vai_tro="NV_DA"), db, nd=ceo)
    u, nv = db.get(m.NguoiDung, out["nguoi_dung_id"]), db.get(m.NhanVien, out["nhan_vien_id"])
    assert u.email == "cuong@x.vn" and u.trang_thai == "HOAT_DONG" and kiem_mat_khau("matkhau9", u.mat_khau_hash)
    assert (nv.ho_ten, nv.ma, nv.email, nv.nguoi_dung_id) == ("Lê Văn Cường", "NV03", "cuong@x.vn", u.id)
    assert cc.cua_toi(db, nd=u)["nhan_vien"]["ho_ten"] == "Lê Văn Cường"       # đăng nhập xong chấm công được
    with pytest.raises(HTTPException):                                           # duyệt lần 2
        cc.duyet_dang_ky(r.id, cc.DuyetDangKyVao(vai_tro="NV_DA"), db, nd=ceo)


def test_dang_ky_gan_ho_so_co_san_va_tu_choi(db):
    m.DangKyNhanVien.__table__.create(db.get_bind())
    ceo = db.get(m.NguoiDung, 3)
    db.add(m.NhanVien(ma="NV09", ho_ten="Phạm Dũng", trang_thai="DANG_LAM", email="dung@x.vn")); db.commit()
    hs = db.query(m.NhanVien).filter_by(ma="NV09").one()
    cc.dang_ky(cc.DangKyVao(ho_ten="Phạm Dũng", email="dung@x.vn", mat_khau="123456"), db)
    cc.dang_ky(cc.DangKyVao(ho_ten="Người lạ", email="la@x.vn", mat_khau="123456"), db)
    ds = cc.ds_dang_ky(db, nd=ceo)
    dk_dung = next(x for x in ds["cho_duyet"] if x["email"] == "dung@x.vn")
    assert dk_dung["goi_y_nhan_vien_id"] == hs.id                                # gợi ý gắn đúng hồ sơ theo email
    out = cc.duyet_dang_ky(dk_dung["id"], cc.DuyetDangKyVao(vai_tro="NV_DA", nhan_vien_id=hs.id), db, nd=ceo)
    assert out["nhan_vien_id"] == hs.id and db.get(m.NhanVien, hs.id).nguoi_dung_id == out["nguoi_dung_id"]
    assert db.query(m.NhanVien).filter_by(ho_ten="Phạm Dũng").count() == 1      # không tạo hồ sơ trùng
    la = next(x for x in ds["cho_duyet"] if x["email"] == "la@x.vn")
    r = cc.tu_choi_dang_ky(la["id"], cc.TuChoiDangKyVao(ly_do="Không phải nhân viên"), db, nd=ceo)
    assert r["trang_thai"] == "TU_CHOI" and db.query(m.NguoiDung).filter_by(email="la@x.vn").count() == 0


def test_tu_choi_anh_qua_30_phut(db):
    an = db.get(m.NguoiDung, 1)
    with pytest.raises(HTTPException) as e:                              # 31 phút → từ chối, không tạo phiên
        _bd(db, 1, an, tuoi="1860")
    assert e.value.status_code == 400 and "30 phút" in e.value.detail
    assert db.query(m.ChamCongAnh).count() == 0
    r = _bd(db, 1, an, tuoi="1700")                                      # 28 phút (sóng yếu) → nhận + cảnh báo
    assert any("chụp trước khi gửi 28 phút" in c for c in r["canh_bao"])
    with pytest.raises(HTTPException):                                   # kết thúc bằng ảnh cũ → từ chối, phiên vẫn mở
        _kt(db, r["id"], an, tuoi="3600")
    assert db.get(m.ChamCongAnh, r["id"]).ket_thuc_luc is None
    assert _kt(db, r["id"], an, tuoi="10")["ket_thuc_luc"] is not None


class _DriveGia:
    """Drive giả: ghi lại thư mục / tệp đã tạo; `hong=True` → mọi lệnh tải lên đều lỗi."""
    def __init__(self):
        self.thu_muc, self.tep, self.rac, self.hong = {}, [], [], False

    def tim_hoac_tao_thu_muc(self, ten, cha):
        return self.thu_muc.setdefault((cha, ten), f"F{len(self.thu_muc) + 1}")

    def tai_len(self, data, ten, cha, mime="image/jpeg", mo_ta=""):
        if self.hong:
            raise RuntimeError("Drive báo 403")
        assert data[:2] == b"\xff\xd8"                                   # đúng ảnh JPEG đã đóng dấu
        self.tep.append((cha, ten, mo_ta))
        return f"T{len(self.tep)}"

    def bo_vao_thung_rac(self, fid):
        self.rac.append(fid)


@pytest.fixture()
def drive(monkeypatch):
    g = _DriveGia()
    monkeypatch.setattr(cc.drive_gateway, "dang_bat", lambda: True)
    monkeypatch.setattr(cc.drive_gateway, "thu_muc_goc", lambda: "GOC")
    for f in ("tim_hoac_tao_thu_muc", "tai_len", "bo_vao_thung_rac"):
        monkeypatch.setattr(cc.drive_gateway, f, getattr(g, f))
    return g


def test_chep_anh_len_drive_thang_ngay_nhan_vien(db, drive):
    an, ceo = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 3)
    r = _bd(db, 1, an)
    assert cc.dong_bo_drive(db) == {"bat": True, "da_day": 1, "loi": None}
    duong = {v: k for k, v in drive.thu_muc.items()}
    cha, ten, mo_ta = drive.tep[0]
    chuoi = []
    while cha != "GOC":
        goc, t = duong[cha]; chuoi.insert(0, t); cha = goc
    assert chuoi == ["2026-11", "30-11-2026", "Nguyễn Văn An - NV01"]
    assert ten == "080005_BAT-DAU_Lắp bơm định lượng.jpg" and "COA-25" in mo_ta
    p = db.get(m.ChamCongAnh, r["id"])
    assert p.drive_bd_id == "T1" and p.drive_kt_id is None
    assert cc.dong_bo_drive(db)["da_day"] == 0                           # không chép lại ảnh đã có
    db.gio["t"] = datetime(2026, 11, 30, 11, 30, 0)
    k = _kt(db, r["id"], an)
    cc.dong_bo_drive(db)
    assert drive.tep[1][1].startswith("113000_KET-THUC_") and len(drive.thu_muc) == 3   # dùng lại thư mục cũ
    ds = cc.danh_sach("2026-11-01", "2026-11-30", None, db, nd=ceo)
    assert ds["phien"][0]["drive_bat_dau"] == "https://drive.google.com/file/d/T1/view"
    assert k["id"] == r["id"]
    cc.huy_phien(r["id"], db, nd=ceo)                                    # hủy phiên → ảnh Drive vào thùng rác
    assert sorted(drive.rac) == ["T1", "T2"]


def test_drive_loi_khong_chan_cham_cong_va_day_bu(db, drive):
    an = db.get(m.NguoiDung, 1)
    drive.hong = True
    r = _bd(db, 1, an)                                                   # chấm công vẫn thành công
    kq = cc.dong_bo_drive(db)
    assert kq["da_day"] == 0 and "403" in kq["loi"]
    assert db.get(m.ChamCongAnh, r["id"]).drive_bd_id is None
    drive.hong = False                                                   # Drive hết lỗi → lượt sau đẩy bù
    assert cc.dong_bo_drive(db)["da_day"] == 1


def test_drive_tat_thi_bo_qua(db, monkeypatch):
    monkeypatch.setattr(cc.drive_gateway, "dang_bat", lambda: False)
    _bd(db, 1, db.get(m.NguoiDung, 1))
    assert cc.dong_bo_drive(db) == {"bat": False, "da_day": 0, "loi": None}


def test_drive_gateway_tao_yeu_cau_dung(monkeypatch):
    import json as _json
    import urllib.parse as up
    from app import drive_gateway as dg
    goi = []

    def _goi(url, data=None, method="GET", content_type=None):
        goi.append((url, data, method, content_type))
        if method == "GET":
            return {"files": []}
        return {"id": "X1"}
    monkeypatch.setattr(dg, "_goi", _goi)
    dg._thu_muc_cache.clear()
    assert dg.tim_hoac_tao_thu_muc("Đội 'A'/B", "GOC") == "X1"
    q = up.parse_qs(up.urlparse(goi[0][0]).query)
    assert "name = 'Đội \\'A\\'_B'" in q["q"][0] and "'GOC' in parents" in q["q"][0]
    assert q["supportsAllDrives"] == ["true"] and q["corpora"] == ["allDrives"]
    assert _json.loads(goi[1][1])["parents"] == ["GOC"]
    assert dg.tim_hoac_tao_thu_muc("Đội 'A'/B", "GOC") == "X1" and len(goi) == 2       # cache, không gọi lại
    assert dg.tai_len(b"\xff\xd8abc", "08:00 a.jpg", "F9", mo_ta="m") == "X1"
    url, body, method, ct = goi[-1]
    assert "uploadType=multipart" in url and "supportsAllDrives=true" in url and ct.startswith("multipart/related; boundary=")
    assert b'"parents": ["F9"]' in body and b"08_00 a.jpg" in body and b"\xff\xd8abc" in body



def test_ke_hoach_bao_cao_trong_ngay_va_danh_gia(db):
    an, binh, ceo = (db.get(m.NguoiDung, i) for i in (1, 2, 3))
    for sai in (dict(muc_tieu=" "), dict(gio_tu="25:00"), dict(gio_tu="17:00", gio_den="08:00")):
        with pytest.raises(HTTPException) as e:                          # thiếu mục tiêu / giờ sai / giờ ngược
            _bd(db, 1, an, **sai)
        assert e.value.status_code == 400
    assert db.query(m.ChamCongAnh).count() == 0
    r = _bd(db, 1, an, gio_tu="8:5", gio_den="16:30")
    assert (r["muc_tieu"], r["gio_du_kien_tu"], r["gio_du_kien_den"]) == ("Lắp xong 2 bơm định lượng", "08:05", "16:30")
    with pytest.raises(HTTPException):                                   # chưa kết thúc → chưa đánh giá được
        cc.danh_gia(r["id"], cc.DanhGiaVao(sao=4), db, nd=ceo)
    for sai in (None, "", "120", "abc"):                                 # % bắt buộc, 0–100
        with pytest.raises(HTTPException):
            _kt(db, r["id"], an, phan_tram=sai)
    k = _kt(db, r["id"], an, phan_tram="75")
    assert k["phan_tram"] == 75 and k["tu_danh_gia"] == "Còn 1 bơm chờ vật tư"
    with pytest.raises(HTTPException):                                   # nhân viên không tự chấm sao
        cc.danh_gia(r["id"], cc.DanhGiaVao(sao=5), db, nd=binh)
    with pytest.raises(HTTPException):
        cc.danh_gia(r["id"], cc.DanhGiaVao(sao=6), db, nd=ceo)
    d = cc.danh_gia(r["id"], cc.DanhGiaVao(sao=4, nhan_xet=" Tốt, nhớ gọi vật tư sớm "), db, nd=ceo)
    assert d["ql_sao"] == 4 and d["ql_nhan_xet"] == "Tốt, nhớ gọi vật tư sớm"
    assert cc.cua_toi(db, nd=an)["gan_day"][0]["ql_sao"] == 4             # nhân viên xem được đánh giá
    db.gio["t"] = datetime(2026, 12, 1, 8, 0, 0)                          # hôm sau: phiên mới, báo cáo lại
    r2 = _bd(db, 1, an, muc_tieu="Đi ống hóa chất tới bể phản ứng")
    assert r2["muc_tieu"].startswith("Đi ống") and r2["phan_tram"] is None and r2["ql_sao"] is None
    ds = cc.danh_sach("2026-11-01", "2026-12-01", None, db, nd=ceo)
    t = ds["tong"][0]
    assert (t["phan_tram_tb"], t["sao_tb"], t["cho_danh_gia"]) == (75, 4.0, 0)
    assert cc.xuat_excel("2026-11-01", "2026-12-01", None, db, nd=ceo).media_type.endswith("sheet")


# ---------------- 🔗 nối chấm công / tăng ca app chính ----------------
from app import cham_cong_anh_cong as cong                                     # noqa: E402


def test_chia_tang_ca_theo_quy_tac():
    D = lambda d, h, mi=0: datetime(2026, 12, d, h, mi)
    gio = lambda bd, kt, le=(): {k: round(v[0]) for k, v in cong.chia_tang_ca(bd, kt, le).items()}
    assert gio(D(1, 8), D(1, 17)) == {}                                             # thứ 3, đúng giờ hành chính
    assert gio(D(1, 7, 30), D(1, 19)) == {(date(2026, 12, 1), "OT_THUONG"): 150}    # 30' sáng + 2h tối
    assert gio(D(5, 8), D(5, 17)) == {}                                             # thứ 7 = ngày làm bình thường
    assert gio(D(6, 8), D(6, 12)) == {(date(2026, 12, 6), "OT_CUOI_TUAN"): 240}     # Chủ nhật
    assert gio(D(2, 8), D(2, 12), {date(2026, 12, 2)}) == {(date(2026, 12, 2), "OT_LE"): 240}
    qua_dem = gio(D(5, 20), D(6, 2))                                                # thứ 7 20h → CN 2h
    assert qua_dem == {(date(2026, 12, 5), "OT_THUONG"): 240, (date(2026, 12, 6), "OT_CUOI_TUAN"): 120}
    assert cong._gio_tron(14) == 0 and cong._gio_tron(29) == 0.25 and cong._gio_tron(150) == 2.5


@pytest.fixture()
def db_cong(db):
    return db


def test_noi_cham_cong_va_tang_ca_app_chinh(db_cong):
    db = db_cong
    an, ceo = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 3)
    db.gio["t"] = datetime(2026, 11, 30, 7, 30, 0)                     # thứ 2, vào sớm 7:30
    r = _bd(db, 1, an, gio_tu="07:30", gio_den="19:00")
    cc_ = db.query(m.ChamCong).filter_by(nhan_vien_id=1, ngay=date(2026, 11, 30)).one()
    assert str(cc_.gio_vao) == "07:30:00" and cc_.gio_ra is None
    db.gio["t"] = datetime(2026, 11, 30, 19, 10, 0)
    k = _kt(db, r["id"], an)
    assert str(db.query(m.ChamCong).one().gio_ra) == "19:10:00"
    ot = db.query(m.NgayNghiOt).one()
    assert (ot.loai, float(ot.so_gio), ot.trang_thai, ot.tt_tu, ot.tt_den) == ("OT_THUONG", 2.5, "CHO_DUYET", "07:30", "19:10")
    assert ot.ghi_chu.startswith(cong.NHAN) and k["tang_ca"] == [{"loai": "OT_THUONG", "ten": "ngoài giờ", "gio": 2.5}]
    # quản lý đã duyệt, sau đó thêm ngày 30/11 là ngày lễ → tính lại thành OT_LE cả ngày, chờ duyệt lại
    ot.trang_thai = "DA_DUYET"; db.commit()
    cc.them_ngay_le(cc.NgayLeVao(ngay=date(2026, 11, 30), ten="Lễ thử"), db, nd=ceo)
    rows = {x.loai: x for x in db.query(m.NgayNghiOt).all()}
    assert set(rows) == {"OT_LE"} and float(rows["OT_LE"].so_gio) == 11.5 and rows["OT_LE"].trang_thai == "CHO_DUYET"
    cc.xoa_ngay_le(date(2026, 11, 30), db, nd=ceo)
    assert [(x.loai, float(x.so_gio)) for x in db.query(m.NgayNghiOt).all()] == [("OT_THUONG", 2.5)]
    # hủy phiên → bỏ dòng tăng ca và giờ vào / ra do phiên đó ghi
    cc.huy_phien(r["id"], db, nd=ceo)
    assert db.query(m.NgayNghiOt).count() == 0
    c2 = db.query(m.ChamCong).one()
    assert c2.gio_vao is None and c2.gio_ra is None


def test_gop_gio_nhap_tay_va_khong_ghi_de_tang_ca_tay(db_cong):
    db = db_cong
    an = db.get(m.NguoiDung, 1)
    d = date(2026, 11, 30)
    from datetime import time as _t
    db.add(m.ChamCong(nhan_vien_id=1, ngay=d, gio_vao=_t(7, 50), gio_ra=_t(21, 0)))     # HR nhập tay
    db.add(m.NgayNghiOt(nhan_vien_id=1, ngay=d, loai="OT_THUONG", so_gio=3, so_ngay=0, ghi_chu="Đăng ký OT",
                        trang_thai="DA_DUYET")); db.commit()
    db.gio["t"] = datetime(2026, 11, 30, 8, 30, 0)
    r = _bd(db, 1, an)
    db.gio["t"] = datetime(2026, 11, 30, 18, 0, 0)
    k = _kt(db, r["id"], an)
    c = db.query(m.ChamCong).one()
    assert (str(c.gio_vao), str(c.gio_ra)) == ("07:50:00", "21:00:00")                # giữ sớm nhất / muộn nhất
    ots = db.query(m.NgayNghiOt).all()
    assert len(ots) == 1 and ots[0].ghi_chu == "Đăng ký OT" and float(ots[0].so_gio) == 3   # không ghi đè, không trùng
    assert any("nhập tay" in x for x in k["canh_bao_cong"])


def test_ngay_le_chi_ceo_va_tang_ca_chu_nhat(db_cong):
    db = db_cong
    an, ceo = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 3)
    with pytest.raises(HTTPException):
        cc.them_ngay_le(cc.NgayLeVao(ngay=date(2026, 12, 25), ten="X"), db, nd=an)
    cc.them_ngay_le(cc.NgayLeVao(ngay=date(2027, 2, 6), ten="  Mùng 1   Tết "), db, nd=ceo)
    assert cc.ds_ngay_le(2027, db, nd=ceo)["ngay_le"] == [{"ngay": "2027-02-06", "ten": "Mùng 1 Tết"}]
    db.gio["t"] = datetime(2026, 12, 6, 9, 0, 0)                                      # Chủ nhật
    r = _bd(db, 1, an, gio_tu="09:00", gio_den="12:00")
    db.gio["t"] = datetime(2026, 12, 6, 12, 5, 0)
    _kt(db, r["id"], an)
    ot = db.query(m.NgayNghiOt).one()
    assert (ot.loai, float(ot.so_gio)) == ("OT_CUOI_TUAN", 3.0)
    ds = cc.danh_sach("2026-12-01", "2026-12-06", None, db, nd=ceo)
    assert ds["tong"][0]["gio_tang_ca"] == 3.0


def test_tang_ca_tu_anh_bao_nhom_chat(db_cong, monkeypatch):
    db = db_cong
    an = db.get(m.NguoiDung, 1)
    gui = []

    class _Chat:
        def gui_phong(self, text):
            gui.append(text)
            return {"ok": True}
    import app.chat_gateway as cg
    monkeypatch.setattr(cg, "dang_bat", lambda: True)
    monkeypatch.setattr(cg, "lay_chat_provider", lambda: _Chat())
    db.gio["t"] = datetime(2026, 11, 30, 15, 0, 0)                     # thứ 2, 15:00 → 17:00: không tăng ca
    r = _bd(db, 1, an)
    db.gio["t"] = datetime(2026, 11, 30, 17, 5, 0)
    assert _kt(db, r["id"], an)["chat_tang_ca"] is None and gui == []
    db.gio["t"] = datetime(2026, 11, 30, 17, 30, 0)                    # 17:30 → 19:45: 2.25h ngoài giờ
    r2 = _bd(db, 2, an, gio_tu="17:30", gio_den="19:30", muc_tieu="Đi ống xong khu bể")
    db.gio["t"] = datetime(2026, 11, 30, 19, 45, 0)
    k = _kt(db, r2["id"], an, phan_tram="90")
    assert k["chat_tang_ca"] == {"ok": True} and len(gui) == 1
    tin = gui[0]
    # khung giờ gộp cả 5 phút ngoài giờ của phiên trước (17:00–17:05) → 17:00–19:45, tổng 2h20 làm tròn xuống 2.25h
    assert "TĂNG CA (chấm công ảnh) — Nguyễn Văn An" in tin and "Ngày 30/11: 2.25h (ngày thường) · 17:00–19:45" in tin
    assert "Đi ống PVC — hoàn thành 90%" in tin and "CHỜ DUYỆT" in tin


def test_tang_ca_theo_ca_qua_8h_ngay():
    """NV làm theo ca: cộng phiên bắt đầu cùng ngày; phần vượt 8h là tăng ca; ca đêm tính cho ngày vào ca."""
    D = lambda d, h, mi=0: datetime(2026, 12, d, h, mi)
    P = lambda i, bd, kt: SimpleNamespace(id=i, bat_dau_luc=bd, ket_thuc_luc=kt)
    tc = cong.tang_ca_theo_ca([P(1, D(6, 6), D(6, 14)),                          # CN 8h đúng → không tăng ca
                               P(2, D(7, 6), D(7, 11)), P(3, D(7, 12), D(7, 16, 30)),   # 5h + 4.5h → vượt 1.5h
                               P(4, D(8, 22), D(9, 7)),                          # ca đêm 9h → vượt 1h, thuộc ngày 8
                               P(5, D(10, 8), None)])                            # đang làm → chưa tính
    assert set(tc) == {3, 4}
    assert round(tc[3][0]) == 90 and tc[3][1] == D(7, 15) and tc[3][2] == D(7, 16, 30)
    assert round(tc[4][0]) == 60 and tc[4][1] == D(9, 6)


def test_nhan_vien_lam_theo_ca_vao_app_chinh(db_cong):
    db = db_cong
    an, ceo = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 3)
    with pytest.raises(HTTPException) as e:                                  # chỉ CEO / Admin bật được
        cc.dat_lam_theo_ca(1, cc.LamTheoCaVao(lam_theo_ca=True), db, nd=an)
    assert e.value.status_code == 403
    # Chủ nhật 06/12: ca 6:00–15:30 (9.5h). Chưa bật theo ca → cả 9.5h là tăng ca Chủ nhật
    db.gio["t"] = datetime(2026, 12, 6, 6, 0, 0)
    r = _bd(db, 1, an, gio_tu="06:00", gio_den="14:00")
    db.gio["t"] = datetime(2026, 12, 6, 15, 30, 0)
    _kt(db, r["id"], an)
    assert [(x.loai, float(x.so_gio)) for x in db.query(m.NgayNghiOt).all()] == [("OT_CUOI_TUAN", 9.5)]
    # bật làm theo ca → tính lại: Chủ nhật như ngày thường, chỉ phần vượt 8h = 1.5h tăng ca thường
    db.gio["t"] = datetime(2026, 12, 7, 9, 0, 0)
    kq = cc.dat_lam_theo_ca(1, cc.LamTheoCaVao(lam_theo_ca=True), db, nd=ceo)
    assert kq["lam_theo_ca"] is True and kq["tinh_lai_ngay"] == 1
    ot = db.query(m.NgayNghiOt).one()
    assert (ot.loai, float(ot.so_gio), ot.tt_tu, ot.tt_den, ot.trang_thai) == ("OT_THUONG", 1.5, "14:00", "15:30", "CHO_DUYET")
    assert next(x for x in cc.ds_nhan_vien(db, nd=ceo) if x["id"] == 1)["lam_theo_ca"] is True
    ds = cc.danh_sach("2026-12-06", "2026-12-06", None, db, nd=ceo)
    assert ds["phien"][0]["tang_ca"] == [{"loai": "OT_THUONG", "ten": "ngoài giờ", "gio": 1.5}]
    assert ds["tong"][0]["gio_tang_ca"] == 1.5 and ds["tong"][0]["lam_theo_ca"] is True
    # thứ 3 08/12: 7:00–12:00 rồi 13:00–16:00 = 8h → đủ công, KHÔNG tăng ca (dù ngoài khung 8–17 cũng không tính)
    for a, b in (((7, 0), (12, 0)), ((13, 0), (16, 0))):
        db.gio["t"] = datetime(2026, 12, 8, *a)
        r = _bd(db, 1, an)
        db.gio["t"] = datetime(2026, 12, 8, *b)
        _kt(db, r["id"], an)
    assert db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 8)).count() == 0
    # làm thêm 16:30–18:00 → 1.5h vượt 8h
    db.gio["t"] = datetime(2026, 12, 8, 16, 30, 0)
    r = _bd(db, 2, an)
    db.gio["t"] = datetime(2026, 12, 8, 18, 0, 0)
    k = _kt(db, r["id"], an)
    assert k["tang_ca"] == [{"loai": "OT_THUONG", "ten": "ngoài giờ", "gio": 1.5}]
    assert float(db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 8)).one().so_gio) == 1.5
    # tắt lại → về quy tắc thường: CN 06/12 → 9.5h tăng ca Chủ nhật
    cc.dat_lam_theo_ca(1, cc.LamTheoCaVao(lam_theo_ca=False), db, nd=ceo)
    assert float(db.query(m.NgayNghiOt).filter_by(ngay=date(2026, 12, 6), loai="OT_CUOI_TUAN").one().so_gio) == 9.5


def test_tin_tang_ca_ghi_ro_lam_theo_ca():
    t = cong.tin_tang_ca("Trầm Bê Tô", [{"ngay": date(2026, 12, 6), "loai": "OT_THUONG", "gio": 1.5, "tu": "14:00",
                                         "den": "15:30", "cu": None, "theo_ca": True}])
    assert "1.5h (làm theo ca, vượt 8h/ngày)" in t
