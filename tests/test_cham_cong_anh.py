"""
⏱ Chấm công theo tác vụ bằng ảnh (mig 173): giờ do máy chủ chốt, 1 phiên mở / người, chỉ việc giao cho mình,
quyền xem ảnh / bảng chấm công, hủy phiên, đóng dấu ảnh. Không cần PostgreSQL (SQLite) — ảnh lưu thư mục tạm.
"""
import asyncio
import io
from datetime import datetime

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
    for t in (m.VaiTro, m.NguoiDung, m.NhanVien, m.GiaoViec, m.ChamCongAnh):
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


def _bd(db, gv_id, nd, tuoi="3", vi_do="10.77", kinh_do="106.69", sai_so="12"):
    return asyncio.run(cc.bat_dau(giao_viec_id=gv_id, anh=_up(), tuoi_anh=tuoi, vi_do=vi_do, kinh_do=kinh_do,
                                  sai_so=sai_so, ghi_chu=None, db=db, nd=nd))


def _kt(db, cc_id, nd, tuoi="2"):
    return asyncio.run(cc.ket_thuc(cc_id, anh=_up(), tuoi_anh=tuoi, vi_do=None, kinh_do=None, sai_so=None,
                                   ghi_chu="xong", db=db, nd=nd))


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
