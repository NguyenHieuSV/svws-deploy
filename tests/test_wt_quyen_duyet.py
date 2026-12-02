"""
Duyệt tăng ca / nghỉ phép giữ như cũ: chỉ người có quyền DUYỆT Working time mới duyệt được.
GET /nhan-su/working-time trả thêm `duoc_duyet` để app điện thoại /cham-cong chỉ hiện nút Duyệt cho đúng người.
"""
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import tests.conftest  # noqa: F401  (JSONB → SQLite)
from app import models as m
from app.database import Base
from app.rbac import yeu_cau
from app.routers import nhan_su as ns


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setattr(ns, "ghi_audit", lambda *a, **k: None)
    eng = create_engine("sqlite://")
    for t in Base.metadata.sorted_tables:
        try:
            t.create(eng)
        except Exception:
            pass
    s = sessionmaker(eng)()
    n = {}

    @event.listens_for(s, "before_flush")
    def _ids(sess, _c, _i):
        for o in sess.new:
            if hasattr(type(o), "id") and getattr(o, "id", None) is None:
                n[type(o)] = n.get(type(o), 0) + 1
                o.id = n[type(o)]
    s.add_all([m.VaiTro(ma="TP_QLNB", ten="Duyệt"), m.VaiTro(ma="KE_TOAN", ten="Chỉ xem")]); s.flush()
    s.add_all([m.PhanQuyen(vai_tro_id=1, module=ns.MODULE_WT, muc="DUYET"),
               m.PhanQuyen(vai_tro_id=2, module=ns.MODULE_WT, muc="XEM")])
    s.add_all([m.NguoiDung(email="duyet@x.vn", mat_khau_hash="x", vai_tro_id=1, trang_thai="HOAT_DONG"),
               m.NguoiDung(email="xem@x.vn", mat_khau_hash="x", vai_tro_id=2, trang_thai="HOAT_DONG")]); s.flush()
    s.add(m.NhanVien(ma="NV01", ho_ten="An", trang_thai="DANG_LAM", nguoi_dung_id=None)); s.flush()
    s.add(m.NgayNghiOt(nhan_vien_id=1, ngay=date(2026, 12, 2), loai="NGHI_PHEP", so_ngay=1,
                       trang_thai="CHO_DUYET", ghi_chu="Về quê"))
    s.commit()
    return s


def test_duoc_duyet_theo_quyen_working_time(db):
    duyet, xem = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 2)
    r1 = ns.ds_working_time("2026-12", db, nd=duyet)
    r2 = ns.ds_working_time("2026-12", db, nd=xem)
    assert r1["duoc_duyet"] is True and r2["duoc_duyet"] is False
    assert len(r1["cho_duyet"]) == 1


def test_chi_nguoi_co_quyen_duyet_moi_qua_cua_duyet(db):
    kiem = yeu_cau(ns.MODULE_WT, "DUYET")
    assert kiem(nguoi_dung=db.get(m.NguoiDung, 1), db=db).email == "duyet@x.vn"
    with pytest.raises(HTTPException) as e:
        kiem(nguoi_dung=db.get(m.NguoiDung, 2), db=db)
    assert e.value.status_code == 403
