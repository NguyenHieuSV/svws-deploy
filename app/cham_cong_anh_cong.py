"""🔗 Nối chấm công ẢNH (/cham-cong, bảng cham_cong_anh) sang chấm công & tăng ca của APP CHÍNH (anh Hiếu 01/12/2026).

1. Bảng `cham_cong` (mỗi NV mỗi ngày một dòng): giờ vào = lần chụp BẮT ĐẦU sớm nhất trong ngày, giờ ra = lần chụp
   KẾT THÚC muộn nhất. Gộp với giờ đã có (lấy sớm nhất / muộn nhất) — không xóa số liệu nhập tay.
2. Bảng `ngay_nghi_ot` (Working time & Overtime) — quy tắc anh Hiếu chốt:
     • Thứ 2 – thứ 7, 8:00–17:00 = giờ làm bình thường; phần ngoài 8:00–17:00 → OT_THUONG.
     • Chủ nhật → toàn bộ thời gian → OT_CUOI_TUAN.   • Ngày lễ (bảng ngay_le) → toàn bộ → OT_LE.
   Phiên qua nửa đêm được tách theo từng ngày. Làm tròn XUỐNG theo khối 15 phút (17:00 → 17:10 không tính).
   NV LÀM THEO CA (nhan_vien.lam_theo_ca, anh Hiếu 02/12/2026): không theo khung 8:00–17:00 mà theo SỐ GIỜ TRONG NGÀY —
   cộng các phiên BẮT ĐẦU trong ngày (ca đêm qua 0h vẫn tính cho ngày vào ca); ≤ 8h = đủ công; phần vượt 8h → OT_THUONG.
   Ca vào Chủ nhật / ngày lễ: như mọi người — TOÀN BỘ ca là tăng ca (OT_CUOI_TUAN / OT_LE) (anh Hiếu 02/12/2026 12:01).
   Dòng tăng ca do app ghi có ghi_chu bắt đầu bằng NHAN, trạng thái CHO_DUYET → quản lý duyệt ở Working time như
   đăng ký OT thường (duyệt xong tự cập nhật bảng lương — nhan_su._wt_dong_bo_luong). Số giờ đổi sau khi đã duyệt /
   từ chối → về lại CHO_DUYET để duyệt lại. Ngày đó đã có dòng OT cùng loại do người nhập (đăng ký / HR ghi) →
   KHÔNG ghi đè, không tạo trùng; phiên hiện cảnh báo để quản lý tự đối chiếu.
3. TĂNG CA PHẢI ĐĂNG KÝ (anh Hiếu 02/12/2026 17:47, áp dụng phiên bắt đầu từ HIEU_LUC_DK): «đăng ký» = khung giờ
   DỰ KIẾN NV khai lúc chụp bắt đầu (gio_du_kien_tu – gio_du_kien_den). Tăng ca CHỈ tính phần nằm TRONG khung; phần
   NGOÀI khung (chụp kết thúc trễ, vào sớm…) KHÔNG tính tăng ca — vẫn là giờ làm chính (giờ vào/ra ở bảng chấm công).
   Phiên có phần ngoài khung → nhắn riêng NV yêu cầu báo cáo / giải trình, đánh dấu ⚠ ở app chấm công.
"""
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from .models import ChamCong, ChamCongAnh, NgayLe, NgayNghiOt, NhanVien

GIO_VAO_CHUAN, GIO_RA_CHUAN = time(8, 0), time(17, 0)
GIO_CA_NGAY = 8                                        # NV làm theo ca: quá 8h/ngày mới tính tăng ca
NHAN = "[Chấm công ảnh]"
KHOI_PHUT = 15
_LOAI_OT = ("OT_THUONG", "OT_CUOI_TUAN", "OT_LE")
TEN_OT = {"OT_THUONG": "ngoài giờ", "OT_CUOI_TUAN": "Chủ nhật", "OT_LE": "ngày lễ"}
HIEU_LUC_DK = date(2026, 12, 3)                        # phiên bắt đầu từ ngày này mới áp quy tắc «tăng ca phải đăng ký»
TY_LE_KHONG_DK = 0.0                                   # phần ngoài khung đã khai: không tính tăng ca (giờ làm chính)


def ngay_le_trong(db: Session, d1: date, d2: date) -> dict[date, str]:
    return {r.ngay: r.ten for r in db.query(NgayLe).filter(NgayLe.ngay >= d1, NgayLe.ngay <= d2).all()}


def _giao(a1: datetime, a2: datetime, b1: datetime, b2: datetime) -> float:
    return max(0.0, (min(a2, b2) - max(a1, b1)).total_seconds() / 60)


def khung_dk(p) -> tuple[datetime, datetime] | None:
    """Khung giờ DỰ KIẾN NV khai lúc chụp bắt đầu = phần tăng ca «đã đăng ký». Giờ đến ≤ giờ từ → sang ngày hôm sau."""
    tu, den = getattr(p, "gio_du_kien_tu", None), getattr(p, "gio_du_kien_den", None)
    if not tu or not den:
        return None
    try:
        a = datetime.combine(p.bat_dau_luc.date(), time.fromisoformat(tu))
        b = datetime.combine(p.bat_dau_luc.date(), time.fromisoformat(den))
    except ValueError:
        return None
    return (a, b + timedelta(days=1)) if b <= a else (a, b)


def xet_dang_ky(p) -> bool:
    return p.bat_dau_luc.date() >= HIEU_LUC_DK


def _phut_dk(p, a: datetime, b: datetime) -> float:
    """Phút của đoạn tăng ca [a, b] được coi là đã đăng ký (phiên trước ngày hiệu lực → coi như đã đăng ký hết)."""
    if p is None or not xet_dang_ky(p):
        return (b - a).total_seconds() / 60
    k = khung_dk(p)
    return _giao(a, b, *k) if k else 0.0


def phut_tinh(ph: float, ph_dk: float) -> float:
    """Phút tăng ca được TÍNH: chỉ phần đã đăng ký (phần ngoài khung × TY_LE_KHONG_DK = 0 → giờ làm chính)."""
    return ph_dk + (ph - ph_dk) * TY_LE_KHONG_DK


def chia_tang_ca(bd: datetime, kt: datetime, le: dict | set) -> dict[tuple[date, str], tuple[float, datetime, datetime]]:
    """Tách một phiên [bd, kt] thành phút tăng ca theo (ngày, loại) → (phút, lúc đầu, lúc cuối của phần tăng ca)."""
    return {k: (v[0], v[2], v[3]) for k, v in _chia(bd, kt, le, None).items()}


def chia_tang_ca_dk(p, le: dict | set) -> dict[tuple[date, str], tuple[float, float, datetime, datetime]]:
    """Như chia_tang_ca nhưng kèm phút ĐÃ ĐĂNG KÝ: (ngày, loại) → (phút thực, phút đã đăng ký, đầu, cuối)."""
    return _chia(p.bat_dau_luc, p.ket_thuc_luc, le, p)


def _chia(bd, kt, le, p) -> dict[tuple[date, str], tuple[float, float, datetime, datetime]]:
    out: dict[tuple[date, str], tuple[float, float, datetime, datetime]] = {}
    if kt is None or kt <= bd:
        return out
    d = bd.date()
    while datetime.combine(d, time.min) < kt:
        d0, d1 = datetime.combine(d, time.min), datetime.combine(d + timedelta(days=1), time.min)
        s1, s2 = max(bd, d0), min(kt, d1)
        if s2 > s1:
            if d in le:
                doan = [(s1, s2, "OT_LE")]
            elif d.weekday() == 6:
                doan = [(s1, s2, "OT_CUOI_TUAN")]
            else:
                g8, g17 = datetime.combine(d, GIO_VAO_CHUAN), datetime.combine(d, GIO_RA_CHUAN)
                doan = [(s1, min(s2, g8), "OT_THUONG"), (max(s1, g17), s2, "OT_THUONG")]
            for a, b, loai in doan:
                if b > a:
                    ph, dk, dau, cuoi = out.get((d, loai), (0.0, 0.0, a, b))
                    out[(d, loai)] = (ph + (b - a).total_seconds() / 60, dk + _phut_dk(p, a, b), min(dau, a), max(cuoi, b))
        d += timedelta(days=1)
    return out


def tang_ca_theo_ca(phien, le: dict | set = ()) -> dict[int, tuple[float, datetime, datetime, str]]:
    """NV làm theo ca, xếp theo NGÀY VÀO CA (ngày bắt đầu phiên):
    • Chủ nhật / ngày lễ → toàn bộ phiên là tăng ca OT_CUOI_TUAN / OT_LE (như mọi người).
    • Thứ 2 – thứ 7 → cộng dồn các phiên đã xong trong ngày theo giờ bắt đầu; phần vượt 8h → OT_THUONG.
    Trả {id phiên: (phút tăng ca, lúc bắt đầu phần tăng ca, lúc kết thúc, loại)} — chỉ các phiên có tăng ca."""
    theo_ngay: dict[date, list] = {}
    for p in phien:
        if p.ket_thuc_luc and p.ket_thuc_luc > p.bat_dau_luc:
            theo_ngay.setdefault(p.bat_dau_luc.date(), []).append(p)
    out: dict[int, tuple[float, datetime, datetime, str]] = {}
    for d, ds in theo_ngay.items():
        nghi = "OT_LE" if d in le else ("OT_CUOI_TUAN" if d.weekday() == 6 else None)
        if nghi:                                       # vào ca Chủ nhật / lễ → cả ca là tăng ca
            for p in ds:
                out[p.id] = ((p.ket_thuc_luc - p.bat_dau_luc).total_seconds() / 60, p.bat_dau_luc, p.ket_thuc_luc, nghi)
            continue
        da = 0.0                                       # phút đã làm trong ngày trước phiên này
        for p in sorted(ds, key=lambda x: (x.bat_dau_luc, x.id or 0)):
            dai = (p.ket_thuc_luc - p.bat_dau_luc).total_seconds() / 60
            con = max(0.0, GIO_CA_NGAY * 60 - da)      # phút còn trong 8h chuẩn
            if dai > con:
                out[p.id] = (dai - con, p.bat_dau_luc + timedelta(minutes=con), p.ket_thuc_luc, "OT_THUONG")
            da += dai
    return out


def la_theo_ca(db: Session, nv_id: int) -> bool:
    return bool(db.query(NhanVien.lam_theo_ca).filter(NhanVien.id == nv_id).scalar())


def ot_phien(p, le, tc: dict | None = None) -> dict[tuple[date, str], tuple[float, float, datetime, datetime]]:
    """Tăng ca của MỘT phiên: (ngày, loại) → (phút thực, phút đã đăng ký, đầu, cuối).
    tc: kết quả tang_ca_theo_ca của NV làm theo ca (None = NV thường)."""
    if tc is None:
        return chia_tang_ca_dk(p, le)
    x = tc.get(p.id)
    if not x:
        return {}
    ph, dau, cuoi, loai = x
    return {(p.bat_dau_luc.date(), loai): (ph, _phut_dk(p, dau, cuoi), dau, cuoi)}


def phut_tang_ca_phien(r: ChamCongAnh, le, tc: dict | None = None) -> dict[str, float]:
    """Hiển thị ở từng phiên: phút tăng ca ĐƯỢC TÍNH theo loại (chỉ phần đã đăng ký, chưa làm tròn)."""
    t: dict[str, float] = {}
    for (_, loai), (ph, dk, _, _) in ot_phien(r, le, tc).items():
        t[loai] = t.get(loai, 0) + phut_tinh(ph, dk)
    return t


def phut_khong_dk_phien(r: ChamCongAnh, le, tc: dict | None = None) -> float:
    """Phút tăng ca THỰC TẾ nằm ngoài khung đã đăng ký (cần báo cáo / giải trình)."""
    return sum(ph - dk for ph, dk, _, _ in ot_phien(r, le, tc).values())


def _gio_tron(phut: float) -> float:
    return (int(phut) // KHOI_PHUT) * KHOI_PHUT / 60


def dong_bo_ngay(db: Session, nv_id: int, cac_ngay, gop: bool = True) -> dict:
    """Tính lại giờ vào / ra + tăng ca của NV cho các ngày. gop=False (sau khi HỦY phiên): lấy đúng theo ảnh còn lại.
    Không commit — người gọi commit chung transaction. Trả {"luong": [ngày cần cập nhật lương], "bo_qua": [...]}"""
    ket = {"luong": set(), "bo_qua": [], "moi": []}    # moi: dòng tăng ca vừa tạo / đổi giờ → báo nhóm Chat
    cac_ngay = sorted({d for d in cac_ngay if d})
    if not cac_ngay:
        return ket
    d_min, d_max = cac_ngay[0], cac_ngay[-1]
    phien = (db.query(ChamCongAnh).filter(ChamCongAnh.nhan_vien_id == nv_id,
                                          ChamCongAnh.bat_dau_luc < datetime.combine(d_max + timedelta(days=1), time.min),
                                          ChamCongAnh.bat_dau_luc >= datetime.combine(d_min - timedelta(days=2), time.min))
             .all())
    le = ngay_le_trong(db, d_min - timedelta(days=2), d_max)
    theo_ca = la_theo_ca(db, nv_id)
    tc = tang_ca_theo_ca(phien, le) if theo_ca else {}
    for d in cac_ngay:
        # 1) giờ vào / giờ ra bảng cham_cong
        vao = [p.bat_dau_luc.time() for p in phien if p.bat_dau_luc.date() == d]
        ra = [p.ket_thuc_luc.time() for p in phien if p.ket_thuc_luc and p.ket_thuc_luc.date() == d]
        if vao or ra:
            cc = db.query(ChamCong).filter_by(nhan_vien_id=nv_id, ngay=d).first()
            if cc is None:
                cc = ChamCong(nhan_vien_id=nv_id, ngay=d)
                db.add(cc)
            mv, mr = (min(vao) if vao else None), (max(ra) if ra else None)
            if gop:
                cc.gio_vao = min(x for x in (cc.gio_vao, mv) if x) if (cc.gio_vao or mv) else None
                cc.gio_ra = max(x for x in (cc.gio_ra, mr) if x) if (cc.gio_ra or mr) else None
            else:
                cc.gio_vao, cc.gio_ra = mv or cc.gio_vao, mr or cc.gio_ra
        # 2) tăng ca theo loại
        tong: dict[str, list] = {}
        for p in phien:
            # theo ca: tính cho ngày vào ca (vượt 8h / cả ca CN-lễ); thường: tách theo khung 8–17 / CN / lễ
            for (dd, loai), (ph, dk, dau, cuoi) in ot_phien(p, le, tc if theo_ca else None).items():
                if dd != d:
                    continue
                t = tong.setdefault(loai, [0.0, dau, cuoi, [], 0.0])
                t[0] += phut_tinh(ph, dk); t[1] = min(t[1], dau); t[2] = max(t[2], cuoi); t[4] += ph - dk
                t[3].append(f"#{p.id} {dau:%H:%M}–{cuoi:%H:%M}")
        for loai in _LOAI_OT:
            gio = _gio_tron(tong[loai][0]) if loai in tong else 0.0
            dong = db.query(NgayNghiOt).filter_by(nhan_vien_id=nv_id, ngay=d, loai=loai).all()
            cua_app = [x for x in dong if (x.ghi_chu or "").startswith(NHAN)]
            khac = [x for x in dong if x not in cua_app]
            if gio <= 0:
                for x in cua_app:
                    if x.trang_thai == "DA_DUYET":
                        ket["luong"].add(d)
                    db.delete(x)
                continue
            if khac and not cua_app:
                ket["bo_qua"].append(f"{d:%d/%m} {TEN_OT[loai]}: đã có dòng tăng ca nhập tay — không ghi đè")
                continue
            t = tong[loai]
            kdk = _gio_tron(t[4]) if t[4] >= KHOI_PHUT else 0.0
            canh = f"⚠ thêm {kdk:g}h ngoài giờ đăng ký — không tính tăng ca, yêu cầu giải trình. " if kdk else ""
            ghi_chu = (f"{NHAN} {canh}" + ", ".join(t[3]))[:300]
            if cua_app:
                x = cua_app[0]
                for thua in cua_app[1:]:
                    db.delete(thua)
                if float(x.so_gio or 0) != gio:
                    if x.trang_thai == "DA_DUYET":
                        ket["luong"].add(d)
                    x.trang_thai, x.nguoi_duyet, x.ly_do_tu_choi = "CHO_DUYET", None, None
                    ket["moi"].append({"ngay": d, "loai": loai, "gio": gio, "tu": f"{t[1]:%H:%M}", "den": f"{t[2]:%H:%M}",
                                       "cu": float(x.so_gio or 0), "theo_ca": theo_ca, "khong_dk": kdk})
                x.so_gio, x.ghi_chu, x.tt_tu, x.tt_den = gio, ghi_chu, f"{t[1]:%H:%M}", f"{t[2]:%H:%M}"
            else:
                db.add(NgayNghiOt(nhan_vien_id=nv_id, ngay=d, loai=loai, so_gio=gio, so_ngay=0, ghi_chu=ghi_chu,
                                  nguoi_tao=nv_id, trang_thai="CHO_DUYET",
                                  tt_tu=f"{t[1]:%H:%M}", tt_den=f"{t[2]:%H:%M}"))
                ket["moi"].append({"ngay": d, "loai": loai, "gio": gio, "tu": f"{t[1]:%H:%M}", "den": f"{t[2]:%H:%M}",
                                   "cu": None, "theo_ca": theo_ca, "khong_dk": kdk})
    db.flush()
    for d in ket["luong"]:                              # dòng đã duyệt bị đổi / xóa → cập nhật lại bảng lương
        sp = db.begin_nested()                          # lỗi lương không làm hỏng phần chấm công đã ghi
        try:
            from .routers.nhan_su import _wt_dong_bo_luong
            _wt_dong_bo_luong(db, nv_id, d)
            sp.commit()
        except Exception as e:                          # noqa: BLE001
            sp.rollback()
            print(f"[CHAM_CONG_ANH] Không cập nhật được lương {d}: {type(e).__name__}: {str(e).splitlines()[0]}")
    return ket


def tin_giai_trinh(ho_ten: str, r: ChamCongAnh, phut_kdk: float) -> str:
    """Tin nhắn RIÊNG cho NV: làm quá giờ đã đăng ký → yêu cầu báo cáo / giải trình (anh Hiếu 02/12/2026)."""
    kh = f"{r.gio_du_kien_tu}–{r.gio_du_kien_den}" if r.gio_du_kien_tu and r.gio_du_kien_den else "chưa khai"
    return "\n".join([
        f"⚠ *YÊU CẦU BÁO CÁO / GIẢI TRÌNH TĂNG CA — {ho_ten}*",
        f"• Ngày {r.bat_dau_luc:%d/%m/%Y} · {r.ten_cong_viec[:150]}",
        f"• Thực tế: {r.bat_dau_luc:%H:%M}–{r.ket_thuc_luc:%H:%M} · giờ dự kiến đã khai: {kh}",
        f"• Làm ngoài giờ đã đăng ký: {round(phut_kdk)} phút → phần này KHÔNG tính tăng ca (tính là giờ làm chính).",
        "• Vui lòng mở app Chấm công → Việc → mục «⚠ Cần giải trình» để báo cáo lý do làm thêm giờ.",
        "• Tăng ca chỉ được tính khi đã đăng ký: lần sau khai đúng giờ dự kiến (từ … đến …) lúc chụp ảnh bắt đầu.",
    ])


def cac_ngay_cua(r: ChamCongAnh) -> list[date]:
    kt = r.ket_thuc_luc or r.bat_dau_luc
    return [r.bat_dau_luc.date() + timedelta(days=i) for i in range((kt.date() - r.bat_dau_luc.date()).days + 1)]


def tin_tang_ca(ho_ten: str, moi: list[dict], ten_viec: str | None = None, phan_tram: int | None = None,
                muc_tieu: str | None = None) -> str:
    """Tin nhắn nhóm Chat — cùng mẫu «🕐 ĐĂNG KÝ TĂNG CA» của app chính (nhan_su.dang_ky_ot) để quản lý quen mắt."""
    nhan = {"OT_THUONG": "ngày thường", "OT_CUOI_TUAN": "Chủ nhật", "OT_LE": "ngày lễ 🎌"}
    dong = [f"🕐 *TĂNG CA (chấm công ảnh) — {ho_ten}*"]
    for x in sorted(moi, key=lambda z: (z["ngay"], z["loai"])):
        doi = f" (trước {x['cu']:g}h)" if x.get("cu") is not None else ""
        loai = (f"làm theo ca, vượt {GIO_CA_NGAY}h/ngày" if x.get("theo_ca") and x["loai"] == "OT_THUONG"
                else nhan.get(x["loai"], x["loai"]))
        kdk = f" — ⚠ thêm {x['khong_dk']:g}h ngoài giờ đăng ký, không tính" if x.get("khong_dk") else ""
        dong.append(f"• Ngày {x['ngay']:%d/%m}: {x['gio']:g}h ({loai}) · {x['tu']}–{x['den']}{doi}{kdk}")
    if ten_viec:
        dong.append(f"• Công việc: {ten_viec[:150]}" + (f" — hoàn thành {phan_tram}%" if phan_tram is not None else ""))
    if muc_tieu:
        dong.append(f"• Mục tiêu: {muc_tieu[:200]}")
    dong.append("• Giờ lấy từ ảnh chụp bắt đầu / kết thúc (giờ máy chủ)")
    dong.append("• Trạng thái: ⏳ CHỜ DUYỆT — quản lý vào Working time & Report → Duyệt tăng ca")
    return "\n".join(dong)
