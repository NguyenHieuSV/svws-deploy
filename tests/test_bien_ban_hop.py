"""
🎙 Biên bản họp (mig 177): tạo cuộc họp đánh mã <mã DA>-MOM-nnn, nhận đoạn ghi (gửi lại không trùng), chép lời nền
(STT_PROVIDER=DEMO, không gọi mạng), ghép bản chép lời, phân tích (Claude giả) → việc mới + cập nhật việc cũ,
biên bản HTML / Word, kế hoạch dự án. Không cần PostgreSQL (SQLite) — tệp lưu thư mục tạm.
"""
import asyncio
import io
import shutil
import subprocess

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app import bien_ban_hop_service as dv, models as m, stt_gateway
from app.config import settings
from app.routers import bien_ban_hop as r


@pytest.fixture()
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(r, "ghi_audit", lambda *a, **k: None)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    for k in ("R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(settings, "stt_provider", "DEMO")
    monkeypatch.setattr(settings, "anthropic_api_key", "test-key")
    eng = create_engine("sqlite://")
    for t in (m.VaiTro, m.NguoiDung, m.HopCuocHop, m.HopDoanGhi, m.HopViec):
        t.__table__.create(eng)
    s = sessionmaker(eng, expire_on_commit=False)()
    n = {}

    @event.listens_for(s, "before_flush")
    def _ids(sess, _c, _i):
        for o in sess.new:
            if getattr(o, "id", None) is None:
                n[type(o)] = n.get(type(o), 0) + 1
                o.id = n[type(o)]

    s.add(m.VaiTro(ma="NV_DA", ten="NV Dự án"))
    s.flush()
    s.add(m.NguoiDung(email="an@x.vn", mat_khau_hash="x", vai_tro_id=1, trang_thai="HOAT_DONG"))
    s.add(m.NguoiDung(email="binh@x.vn", mat_khau_hash="x", vai_tro_id=1, trang_thai="HOAT_DONG"))
    s.commit()
    hang = []
    monkeypatch.setattr(dv, "xep_hang", lambda i: hang.append(i))      # không bật luồng nền; test tự chạy
    monkeypatch.setattr(dv, "chay_phan_tich_nen", lambda i: True)
    drive = []
    monkeypatch.setattr(dv, "xep_drive", lambda i, bien_ban=False: drive.append((i, bien_ban)))
    monkeypatch.setattr(r, "muc_cua", lambda db_, vt, mod: "THAO_TAC")
    s.hang = hang
    s.drive = drive
    return s


def _tao(db, nd, **k):
    b = dict(ma_du_an="coa-300ww", ten_du_an="XLNT Coats", ten_khach_hang="Coats Phong Phú", tieu_de="Họp khởi động",
             tp_khach_hang="Mr. Han – Kỹ thuật, Ms. Lan – EHS", tp_svws="Nguyễn Lê Hiếu – Giám đốc")
    b.update(k)
    return r.tao_cuoc_hop(r.CuocHopVao(**b), db=db, nd=nd)


def _gui(db, ch_id, nd, thu_tu=None, data=b"x" * 5000, ten="doan.webm"):
    up = UploadFile(file=io.BytesIO(data), filename=ten, headers={"content-type": "audio/webm"})
    return asyncio.run(r.gui_doan(ch_id, tep=up, thu_tu=thu_tu, thoi_luong=300, db=db, nd=nd))


def test_ma_bien_ban_tang_theo_du_an(db):
    an = db.get(m.NguoiDung, 1)
    a = _tao(db, an)
    b = _tao(db, an)
    c = _tao(db, an, ma_du_an="KHAC-01")
    assert a["ma"] == "COA-300WW-MOM-001" and b["ma"] == "COA-300WW-MOM-002" and c["ma"] == "KHAC-01-MOM-001"
    assert a["trang_thai"] == "DANG_GHI"
    with pytest.raises(HTTPException):
        _tao(db, an, ma_du_an="  ")


def test_doan_gui_lai_khong_trung_va_chep_loi(db, monkeypatch):
    an = db.get(m.NguoiDung, 1)
    ch = _tao(db, an)
    monkeypatch.setattr(stt_gateway, "co_ffmpeg", lambda: False)        # gửi nguyên tệp, không cần ffmpeg
    d1 = _gui(db, ch["id"], an, thu_tu=1)
    d1b = _gui(db, ch["id"], an, thu_tu=1)                               # mất sóng, gửi lại
    d2 = _gui(db, ch["id"], an, thu_tu=2)
    assert d1b["trung"] and d1b["id"] == d1["id"] and not d2["trung"]
    assert db.hang == [d1["id"], d2["id"]]
    for i in db.hang:
        dv.xu_ly_doan(i, db=db)
    ds = db.query(m.HopDoanGhi).order_by(m.HopDoanGhi.thu_tu).all()
    assert [d.trang_thai for d in ds] == ["XONG", "XONG"] and "thử nghiệm" in ds[0].van_ban
    assert db.get(m.HopCuocHop, ch["id"]).trang_thai == "DANG_GHI"    # đang ghi thì không đổi trạng thái
    r.ket_thuc_ghi(ch["id"], db=db, nd=an)
    assert db.get(m.HopCuocHop, ch["id"]).trang_thai == "SAN_SANG"
    ban = r.chi_tiet(ch["id"], db=db, _nd=an)["ban_chep_loi"]
    assert ban.startswith("[0:00:00]") and "[0:05:00]" in ban


def test_loi_chep_loi_va_chep_lai(db, monkeypatch):
    an = db.get(m.NguoiDung, 1)
    ch = _tao(db, an)
    monkeypatch.setattr(settings, "stt_provider", "OPENAI")
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(stt_gateway, "co_ffmpeg", lambda: False)
    d = _gui(db, ch["id"], an, thu_tu=1)
    dv.xu_ly_doan(d["id"], db=db)
    dd = db.get(m.HopDoanGhi, d["id"])
    assert dd.trang_thai == "LOI" and "OPENAI_API_KEY" in dd.loi
    monkeypatch.setattr(settings, "stt_provider", "DEMO")
    assert r.chep_lai(ch["id"], db=db, nd=an)["so_doan"] == 1
    dv.xu_ly_doan(d["id"], db=db)
    assert db.get(m.HopDoanGhi, d["id"]).trang_thai == "XONG"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="cần ffmpeg")
def test_ffmpeg_cat_tep_dai(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "hop_doan_giay", 60)
    wav = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=150",
                    "-ar", "16000", "-ac", "1", str(wav)], check=True)
    phan = stt_gateway.chuan_bi(wav.read_bytes(), "a.wav", "audio/wav")
    assert len(phan) == 3 and [p[3] for p in phan] == [0, 60, 120] and all(p[2] == "audio/mpeg" for p in phan)


def _phan_tich_gia(viec_cu_id=None):
    def goi(he, nguoi):
        assert "Bản chép lời cuộc họp" in nguoi and "JSON" in he
        return {"tom_tat": "Thống nhất khảo sát tuần sau.",
                "noi_dung": [{"chu_de": "Lưu lượng", "trao_doi": "Khoảng 300 m³/ngày.", "ket_luan": "Đo lại 3 ngày"}],
                "yeu_cau_khach_hang": [{"noi_dung": "Đạt QCVN 40 cột B", "muc_do": "Bắt buộc", "ghi_chu": ""}],
                "quyet_dinh": ["Khảo sát ngày 10/12"], "van_de_mo": [{"noi_dung": "Điện áp dự phòng", "ben_lam_ro": "Khách hàng"}],
                "rui_ro": [{"noi_dung": "Silicone", "anh_huong": "Bám màng", "bien_phap": "EC"}],
                "viec_moi": [{"cong_viec": "Gửi danh mục tài liệu", "ben": "SVWS", "phu_trach": "Hiếu", "han": "2026-12-08",
                              "uu_tien": "Cao", "can_cu": "anh Hiếu nói gửi trong tuần"},
                             {"cong_viec": "Cung cấp số liệu đồng hồ", "ben": "Đối tác lạ", "han": "không rõ"},
                             {"cong_viec": ""}],
                "cap_nhat_viec_cu": ([{"id": viec_cu_id, "trang_thai": "Hoàn thành", "ghi_chu": "đã gửi"}] if viec_cu_id else [])
                + [{"id": 9999, "trang_thai": "Hoàn thành"}],
                "cuoc_hop_tiep": {"thoi_gian": "15/12/2026", "noi_dung": "Báo cáo khảo sát"}}
    return goi


def test_phan_tich_tao_viec_va_cap_nhat_viec_cu(db):
    an = db.get(m.NguoiDung, 1)
    ch1 = _tao(db, an)
    cu = r.tao_viec(r.ViecVao(ma_du_an="COA-300WW", noi_dung="Gửi hồ sơ năng lực"), db=db, nd=an)
    ch2 = _tao(db, an)
    r.sua_cuoc_hop(ch2["id"], r.CuocHopSua(noi_dung_sua="Nội dung họp đủ dài để phân tích, có nhiều ý kiến của hai bên."),
                   db=db, nd=an)
    assert r.bat_phan_tich(ch2["id"], db=db, nd=an)["trang_thai"] == "DANG_PHAN_TICH"
    dv.phan_tich(ch2["id"], db=db, goi=_phan_tich_gia(cu["id"]))
    ct = r.chi_tiet(ch2["id"], db=db, _nd=an)
    assert ct["trang_thai"] == "DA_PHAN_TICH" and ct["phan_tich"]["tom_tat"]
    assert [(v["noi_dung"], v["ben"], v["han"], v["uu_tien"]) for v in ct["viec"]] == [
        ("Gửi danh mục tài liệu", "SVWS", "2026-12-08", "Cao"), ("Cung cấp số liệu đồng hồ", "SVWS", None, "Trung bình")]
    v_cu = db.get(m.HopViec, cu["id"])
    assert v_cu.trang_thai == "Hoàn thành" and "COA-300WW-MOM-002: đã gửi" in v_cu.ghi_chu
    # phân tích lại → thay việc của chính cuộc họp, không nhân đôi
    dv.phan_tich(ch2["id"], db=db, goi=_phan_tich_gia())
    assert db.query(m.HopViec).filter(m.HopViec.cuoc_hop_id == ch2["id"]).count() == 2
    ds = r.ds_viec("COA-300WW", db=db, _nd=an)
    assert len(ds) == 3 and ds[-1]["trang_thai"] == "Hoàn thành"        # việc xong xếp cuối
    assert ch1["ma"] == "COA-300WW-MOM-001"


def test_phan_tich_loi_giu_trang_thai(db):
    an = db.get(m.NguoiDung, 1)
    ch = _tao(db, an)
    r.sua_cuoc_hop(ch["id"], r.CuocHopSua(noi_dung_sua="x" * 80), db=db, nd=an)

    def hong(he, nguoi):
        raise RuntimeError("Claude báo lỗi 529")
    r.bat_phan_tich(ch["id"], db=db, nd=an)
    dv.phan_tich(ch["id"], db=db, goi=hong)
    c = db.get(m.HopCuocHop, ch["id"])
    assert c.trang_thai == "SAN_SANG" and "529" in c.loi_phan_tich


def test_chan_phan_tich_khi_chua_chep_xong_hoac_rong(db):
    an = db.get(m.NguoiDung, 1)
    ch = _tao(db, an)
    with pytest.raises(HTTPException) as e:
        r.bat_phan_tich(ch["id"], db=db, nd=an)
    assert e.value.status_code == 400
    _gui(db, ch["id"], an, thu_tu=1)
    with pytest.raises(HTTPException) as e:
        r.bat_phan_tich(ch["id"], db=db, nd=an)
    assert e.value.status_code == 409


def test_bien_ban_html_word_va_escape(db):
    an = db.get(m.NguoiDung, 1)
    ch = _tao(db, an, tieu_de="Họp <script>alert(1)</script>")
    r.sua_cuoc_hop(ch["id"], r.CuocHopSua(noi_dung_sua="Nội dung họp đủ dài để phân tích, có nhiều ý kiến của hai bên."),
                   db=db, nd=an)
    dv.phan_tich(ch["id"], db=db, goi=_phan_tich_gia())
    html = r.bien_ban(ch["id"], dinh_dang="html", db=db, _nd=an).body.decode()
    assert "BIÊN BẢN HỌP" in html and "COA-300WW-MOM-001" in html and "<script>" not in html
    assert "data:image/jpeg;base64," in html and "Gửi danh mục tài liệu" in html and "08/12/2026" in html
    assert "Bám màng" not in html                                       # rủi ro là nội bộ, không in
    doc = r.bien_ban(ch["id"], dinh_dang="doc", db=db, _nd=an)
    assert doc.media_type == "application/msword" and "COA-300WW-MOM-001.doc" in doc.headers["content-disposition"]
    assert "KẾ HOẠCH THỰC HIỆN" in r.bien_ban(ch["id"], dinh_dang="text", db=db, _nd=an)["text"]


def test_xoa_chi_nguoi_tao_hoac_duyet(db, monkeypatch):
    an, binh = db.get(m.NguoiDung, 1), db.get(m.NguoiDung, 2)
    ch = _tao(db, an)
    with pytest.raises(HTTPException) as e:
        r.xoa_cuoc_hop(ch["id"], db=db, nd=binh)
    assert e.value.status_code == 403
    monkeypatch.setattr(r, "muc_cua", lambda db_, vt, mod: "DUYET")
    assert r.xoa_cuoc_hop(ch["id"], db=db, nd=binh)["ok"]


def test_sua_viec_kiem_gia_tri(db):
    an = db.get(m.NguoiDung, 1)
    v = r.tao_viec(r.ViecVao(ma_du_an="COA-300WW", noi_dung="Khảo sát"), db=db, nd=an)
    with pytest.raises(HTTPException):
        r.sua_viec(v["id"], r.ViecVao(trang_thai="Xong rồi"), db=db, nd=an)
    out = r.sua_viec(v["id"], r.ViecVao(trang_thai="Đang làm", han="2020-01-01"), db=db, nd=an)
    assert out["trang_thai"] == "Đang làm" and out["qua_han"]


def test_doc_json_co_rao(db):
    assert dv.doc_json('```json\n{"tom_tat": "ok"}\n```') == {"tom_tat": "ok"}
    assert dv.doc_json('Kết quả: {"a": 1} xong') == {"a": 1}
    with pytest.raises(RuntimeError):
        dv.doc_json("không có json")


def _wav(tmp_path, ten, giay):
    p = tmp_path / ten
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={giay}",
                    "-ar", "16000", "-ac", "1", str(p)], check=True)
    return p.read_bytes()


class _DriveGia:
    def __init__(self):
        self.thu_muc, self.tep, self.doc, self.rac, self.n = [], [], [], [], 0

    def _id(self):
        self.n += 1
        return f"F{self.n}"

    def tim_hoac_tao_thu_muc(self, ten, cha):
        self.thu_muc.append((ten, cha))
        return self._id()

    def tai_len_lon(self, data, ten, cha, mime, mo_ta=""):
        self.tep.append((ten, cha, mime, len(data)))
        return self._id()

    def tai_len_google_doc(self, html, ten, cha, mo_ta=""):
        self.doc.append((ten, cha, "BIÊN BẢN HỌP" in html))
        return self._id()

    def bo_vao_thung_rac(self, fid):
        self.rac.append(fid)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="cần ffmpeg")
def test_drive_thu_muc_rieng_ghi_am_gop_va_bien_ban(db, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "drive_bien_ban_folder_id", "GOC")
    an = db.get(m.NguoiDung, 1)
    ch = _tao(db, an)
    for i in (1, 2):
        _gui(db, ch["id"], an, thu_tu=i, data=_wav(tmp_path, f"{i}.wav", 4), ten=f"{i}.wav")
    for i in db.hang:
        dv.xu_ly_doan(i, db=db)
    assert db.drive == []                                     # đang ghi → chưa đưa lên Drive
    r.ket_thuc_ghi(ch["id"], db=db, nd=an)
    assert db.drive == [(ch["id"], False)]
    dg = _DriveGia()
    dv.dong_bo_drive(ch["id"], db=db, dg=dg)
    c = db.get(m.HopCuocHop, ch["id"])
    assert dg.thu_muc == [("COA-300WW", "GOC"), ("COA-300WW-MOM-001 - Họp khởi động", "F1")]
    assert len(dg.tep) == 1 and dg.tep[0][1] == "F2" and dg.tep[0][2] == "audio/mpeg" and dg.tep[0][0].endswith(".mp3")
    assert c.drive_thu_muc_id == "F2" and c.drive_ghi_am_doan == 2 and c.drive_loi is None
    dv.dong_bo_drive(ch["id"], db=db, dg=dg)                  # không có đoạn mới → không tải lại
    assert len(dg.tep) == 1
    _gui(db, ch["id"], an, thu_tu=3, data=_wav(tmp_path, "3.wav", 2), ten="3.wav")
    dv.xu_ly_doan(db.hang[-1], db=db)
    dv.dong_bo_drive(ch["id"], db=db, dg=dg)                  # thêm đoạn → gộp lại, tệp cũ vào Thùng rác
    assert len(dg.tep) == 2 and dg.rac == ["F3"] and db.get(m.HopCuocHop, ch["id"]).drive_ghi_am_doan == 3
    dv.phan_tich(ch["id"], db=db, goi=_phan_tich_gia())
    assert db.drive[-1] == (ch["id"], True)
    dv.dong_bo_drive(ch["id"], db=db, dg=dg, bien_ban=True)
    assert dg.doc == [("COA-300WW-MOM-001 - Biên bản - Họp khởi động", "F2", True)]
    ct = r.chi_tiet(ch["id"], db=db, _nd=an)
    assert ct["drive_thu_muc_url"].endswith("/F2") and "docs.google.com/document" in ct["drive_url"]


def test_drive_loi_ghi_lai_khong_chan(db, monkeypatch):
    monkeypatch.setattr(settings, "drive_bien_ban_folder_id", "GOC")
    an = db.get(m.NguoiDung, 1)
    ch = _tao(db, an)

    class Hong(_DriveGia):
        def tim_hoac_tao_thu_muc(self, ten, cha):
            raise RuntimeError("Drive báo 404")
    dv.dong_bo_drive(ch["id"], db=db, dg=Hong())
    assert "404" in db.get(m.HopCuocHop, ch["id"]).drive_loi


def test_so_cuoc_hop_tim_va_loc(db):
    an = db.get(m.NguoiDung, 1)
    _tao(db, an, tieu_de="Họp khởi động", dia_diem="Nhà máy Phong Phú")
    _tao(db, an, tieu_de="Họp tiến độ tuần 2", ma_du_an="AGT-1500", ten_khach_hang="Agtex")
    assert len(r.ds_cuoc_hop(db=db, _nd=an)) == 2
    assert [c["ma"] for c in r.ds_cuoc_hop(tu_khoa="phong phú", db=db, _nd=an)] == ["COA-300WW-MOM-001"]
    assert [c["ma"] for c in r.ds_cuoc_hop(tu_khoa="AGTEX tuần", db=db, _nd=an)] == ["AGT-1500-MOM-001"]
    assert r.ds_cuoc_hop(trang_thai="DA_PHAN_TICH", db=db, _nd=an) == []
    assert len(r.ds_cuoc_hop(ma_du_an="AGT-1500", db=db, _nd=an)) == 1
