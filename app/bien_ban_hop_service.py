"""🎙 BIÊN BẢN HỌP — xử lý nền (mig 177, anh Hiếu 04/12/2026).

1. CHÉP LỜI: mỗi đoạn ghi âm vào hàng đợi; MỘT luồng nền lần lượt đọc tệp (luu_tru), cắt / chuẩn hóa (stt_gateway.chuan_bi)
   rồi gửi chép lời. Máy chủ khởi động lại → đoạn còn CHO / DANG được xếp lại (khoi_dong_lai()).
2. PHÂN TÍCH: Claude (ANTHROPIC_API_KEY) đọc bản chép lời + việc đang mở của dự án → JSON: tóm tắt, nội dung trao đổi,
   yêu cầu khách hàng, nội dung thống nhất, vấn đề cần làm rõ, rủi ro (nội bộ), việc mới, cập nhật việc cũ, cuộc họp tiếp.
3. BIÊN BẢN: HTML theo thể thức văn bản SVWS (logo gốc base64) — xem / tải Word (.doc) / lưu Google Docs trên Drive.
"""
import base64
import json
import os
import queue
import re
import threading
from datetime import date, datetime
from html import escape

from sqlalchemy import or_

from . import luu_tru, stt_gateway
from .config import settings
from .database import SessionLocal
from .models import HopCuocHop, HopDoanGhi, HopViec
from .nhac_viec_service import gio_hien_tai

TRANG_THAI_VIEC = ["Chưa làm", "Đang làm", "Vướng", "Hoàn thành"]
BEN = ["SVWS", "Khách hàng", "Hai bên"]
UU_TIEN = ["Cao", "Trung bình", "Thấp"]
SO_LAN_THU = 3
_q: "queue.Queue[int]" = queue.Queue()
_worker: threading.Thread | None = None
_khoa = threading.Lock()
_dang_phan_tich: set[int] = set()

# ---------------------------------------------------------------- chép lời

def xep_hang(doan_id: int):
    """Đưa một đoạn vào hàng đợi chép lời (luồng nền tự bật)."""
    global _worker
    _q.put(int(doan_id))
    with _khoa:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_chay, name="hop-stt", daemon=True)
            _worker.start()


def _chay():
    while True:
        did = _q.get()
        try:
            xu_ly_doan(did)
        except Exception as e:                                             # noqa: BLE001
            print(f"[HOP_STT] đoạn {did}: {type(e).__name__}: {e}")
        finally:
            _q.task_done()


def tu_khoa_cuoc_hop(ch: HopCuocHop) -> list[str]:
    ten = []
    for s in (ch.chu_tri, ch.tp_khach_hang, ch.tp_svws):
        for x in re.split(r"[,;\n]", s or ""):
            x = re.split(r"\s+[–-]\s+", x.strip())[0].strip()
            if x:
                ten.append(x)
    return [ch.ma_du_an, ch.ten_khach_hang or "", *ten]


def ngu_canh_cuoc_hop(ch: HopCuocHop) -> str:
    return (f"Cuộc họp dự án {ch.ma_du_an} {ch.ten_du_an or ''} giữa Công ty Sóng Việt (SVWS) và "
            f"{ch.ten_khach_hang or 'khách hàng'} về hệ thống xử lý nước, nước thải. Chủ đề: {ch.tieu_de or ''}. "
            "Tiếng Việt, có thuật ngữ kỹ thuật và tiếng Anh xen kẽ.")


def xu_ly_doan(doan_id: int, db=None):
    """Chép lời một đoạn (gọi trong luồng nền; test gọi trực tiếp với db)."""
    rieng = db is None
    db = db or SessionLocal()
    try:
        d = db.get(HopDoanGhi, doan_id)
        if d is None or d.trang_thai == "XONG":
            return
        ch = db.get(HopCuocHop, d.cuoc_hop_id)
        d.trang_thai, d.loi = "DANG", None
        d.so_lan_thu = (d.so_lan_thu or 0) + 1
        db.commit()
        try:
            data = luu_tru.doc(d.tep)
            phan = stt_gateway.chuan_bi(data, d.ten_tep, d.mime)
            van = []
            for b, ten, mime, bd in phan:
                t = stt_gateway.chep_loi(b, ten, mime, ngu_canh_cuoc_hop(ch), tu_khoa_cuoc_hop(ch))
                if t:
                    van.append((f"[+{bd // 60:02d}:{bd % 60:02d}] " if len(phan) > 1 else "") + t)
            d.van_ban = "\n".join(van).strip()
            d.trang_thai = "XONG"
        except Exception as e:                                             # noqa: BLE001
            d.trang_thai, d.loi = "LOI", str(e)[:500]
        cap_nhat_trang_thai(db, ch)
        db.commit()
        if can_dong_bo_ghi_am(db, ch):
            xep_drive(ch.id)
    finally:
        if rieng:
            db.close()


def cap_nhat_trang_thai(db, ch: HopCuocHop):
    if ch is None or ch.trang_thai in ("DANG_GHI", "DANG_PHAN_TICH"):
        return
    ds = db.query(HopDoanGhi).filter(HopDoanGhi.cuoc_hop_id == ch.id).all()
    dang = any(x.trang_thai in ("CHO", "DANG") for x in ds)
    if dang:
        ch.trang_thai = "CHUYEN_CHU"
    elif ch.trang_thai in ("CHUYEN_CHU", "SAN_SANG"):
        ch.trang_thai = "SAN_SANG"
    ch.cap_nhat_luc = gio_hien_tai()


def khoi_dong_lai():
    """Startup: xếp lại các đoạn chưa chép xong (máy chủ khởi động lại giữa chừng). Lỗi không chặn app."""
    db = SessionLocal()
    try:
        ids = [x for (x,) in db.query(HopDoanGhi.id).filter(HopDoanGhi.trang_thai.in_(("CHO", "DANG")))
               .order_by(HopDoanGhi.id).all()]
        for i in ids:
            xep_hang(i)
        if ids:
            print(f"[HOP_STT] xếp lại {len(ids)} đoạn chưa chép xong")
        # phân tích bị ngắt giữa chừng → trả về Sẵn sàng để bấm lại
        for ch in db.query(HopCuocHop).filter(HopCuocHop.trang_thai == "DANG_PHAN_TICH").all():
            ch.trang_thai = "DA_PHAN_TICH" if ch.phan_tich else "SAN_SANG"
            ch.loi_phan_tich = "Máy chủ khởi động lại khi đang phân tích — bấm Phân tích lại"
        db.commit()
    finally:
        db.close()


def ban_chep_loi(ch: HopCuocHop, doans: list[HopDoanGhi]) -> str:
    """Bản chép lời dùng để phân tích: bản đã sửa tay, hoặc ghép các đoạn theo thứ tự kèm mốc thời gian."""
    if ch.noi_dung_sua and ch.noi_dung_sua.strip():
        return ch.noi_dung_sua.strip()
    out, giay = [], 0
    for d in sorted(doans, key=lambda x: x.thu_tu):
        if d.van_ban:
            out.append(f"[{giay // 3600:01d}:{giay // 60 % 60:02d}:{giay % 60:02d}] {d.van_ban.strip()}")
        giay += int(d.thoi_luong_giay or settings.hop_doan_giay or 300)
    return "\n\n".join(out)

# ---------------------------------------------------------------- phân tích (Claude)

MAU_JSON = ('{"tom_tat":"3-6 câu","noi_dung":[{"chu_de":"","trao_doi":"","ket_luan":""}],'
            '"yeu_cau_khach_hang":[{"noi_dung":"","muc_do":"","ghi_chu":""}],"quyet_dinh":[""],'
            '"van_de_mo":[{"noi_dung":"","ben_lam_ro":""}],"rui_ro":[{"noi_dung":"","anh_huong":"","bien_phap":""}],'
            '"viec_moi":[{"cong_viec":"","ben":"","phu_trach":"","han":"","uu_tien":"","can_cu":""}],'
            '"cap_nhat_viec_cu":[{"id":0,"trang_thai":"","ghi_chu":""}],"cuoc_hop_tiep":{"thoi_gian":"","noi_dung":""}}')


def loi_nhac(ch: HopCuocHop, ban: str, viec_mo: list[dict]) -> tuple[str, str]:
    ngay = ch.ngay.isoformat() if ch.ngay else gio_hien_tai().date().isoformat()
    he = ("Bạn là thư ký kỹ thuật của Công ty TNHH Giải pháp Kỹ thuật Sóng Việt (SVWS), nhà thầu EPC xử lý nước cấp, "
          "nước thải và khí thải. Đọc bản chép lời cuộc họp và trả về DUY NHẤT một đối tượng JSON đúng mẫu, "
          "không kèm chữ nào khác.\nQuy tắc:\n"
          "- Tiếng Việt, văn phong văn bản doanh nghiệp, câu ngắn, không emoji.\n"
          "- Chỉ dùng thông tin có trong bản chép lời và dữ liệu cuộc họp. Không bịa số liệu, tên người, ngày. "
          "Thiếu thì để chuỗi rỗng.\n"
          "- Bản chép lời do máy chuyển từ giọng nói nên có thể sai chính tả, sai thuật ngữ, không tách người nói; "
          "hiểu theo ngữ cảnh kỹ thuật xử lý nước (COD, BOD, TSS, MBR, RO, UF, P&ID, PLC, QCVN…).\n"
          f"- Đổi ngày tương đối («thứ Sáu tuần sau») thành YYYY-MM-DD tính từ ngày họp {ngay}; không có thì \"\".\n"
          f"- \"ben\" chỉ nhận {', '.join(BEN)}. \"uu_tien\" chỉ nhận {', '.join(UU_TIEN)}. "
          "\"muc_do\" chỉ nhận Bắt buộc hoặc Mong muốn.\n"
          "- \"cap_nhat_viec_cu\": chỉ những việc trong danh sách việc đang mở mà cuộc họp nói tới tiến độ; dùng đúng id "
          f"(số); \"trang_thai\" là một trong {', '.join(TRANG_THAI_VIEC)}.\n"
          "- \"rui_ro\" là nhận định NỘI BỘ của SVWS (kỹ thuật, thương mại, tiến độ) rút ra từ cuộc họp.\n"
          f"Mẫu JSON:\n{MAU_JSON}")
    nguoi = (f"Dự án: {ch.ma_du_an} — {ch.ten_du_an or ''}; khách hàng: {ch.ten_khach_hang or ''}\n"
             f"Cuộc họp {ch.ma}: {ch.tieu_de or ''}; ngày {ngay} {ch.gio or ''}; địa điểm {ch.dia_diem or ''}; "
             f"chủ trì {ch.chu_tri or ''}\nThành phần khách hàng: {ch.tp_khach_hang or ''}\n"
             f"Thành phần SVWS: {ch.tp_svws or ''}\n"
             f"Việc đang mở của dự án: {json.dumps(viec_mo, ensure_ascii=False)}\n"
             f"Bản chép lời cuộc họp:\n\"\"\"\n{ban}\n\"\"\"")
    return he, nguoi


def _goi_claude(he: str, nguoi: str) -> dict:
    if not settings.anthropic_api_key:
        raise RuntimeError("Chưa cấu hình ANTHROPIC_API_KEY trên máy chủ")
    import httpx
    body = {"model": settings.anthropic_model, "max_tokens": 12000, "system": he,
            "messages": [{"role": "user", "content": nguoi}]}
    r = httpx.post("https://api.anthropic.com/v1/messages", json=body, timeout=600,
                   headers={"x-api-key": settings.anthropic_api_key, "anthropic-version": "2023-06-01"})
    if r.status_code != 200:
        raise RuntimeError(f"Claude báo lỗi {r.status_code}: {r.text[:300]}")
    txt = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
    return doc_json(txt)


def doc_json(txt: str) -> dict:
    t = (txt or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        out = json.loads(t)
    except ValueError:
        a, b = t.find("{"), t.rfind("}")
        if a < 0 or b <= a:
            raise RuntimeError("Kết quả phân tích không đúng định dạng JSON")
        out = json.loads(t[a:b + 1])
    if not isinstance(out, dict):
        raise RuntimeError("Kết quả phân tích không đúng định dạng")
    return out


def _ngay(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


def ap_dung_phan_tich(db, ch: HopCuocHop, a: dict):
    """Lưu kết quả: thay việc của CHÍNH cuộc họp này, cập nhật việc cũ được nhắc tới."""
    luc = gio_hien_tai()
    db.query(HopViec).filter(HopViec.cuoc_hop_id == ch.id).delete(synchronize_session=False)
    for v in a.get("viec_moi") or []:
        if not isinstance(v, dict) or not str(v.get("cong_viec") or "").strip():
            continue
        db.add(HopViec(ma_du_an=ch.ma_du_an, cuoc_hop_id=ch.id, ma_bien_ban=ch.ma,
                       noi_dung=str(v["cong_viec"]).strip()[:2000],
                       ben=v.get("ben") if v.get("ben") in BEN else "SVWS",
                       phu_trach=(str(v.get("phu_trach") or "").strip()[:200] or None),
                       han=_ngay(v.get("han")),
                       uu_tien=v.get("uu_tien") if v.get("uu_tien") in UU_TIEN else "Trung bình",
                       trang_thai="Chưa làm", can_cu=(str(v.get("can_cu") or "")[:1000] or None),
                       tao_luc=luc, cap_nhat_luc=luc))
    for u in a.get("cap_nhat_viec_cu") or []:
        try:
            vid = int(u.get("id"))
        except (TypeError, ValueError, AttributeError):
            continue
        v = db.get(HopViec, vid)
        if v is None or v.ma_du_an != ch.ma_du_an or v.cuoc_hop_id == ch.id or u.get("trang_thai") not in TRANG_THAI_VIEC:
            continue
        v.trang_thai = u["trang_thai"]
        ghi = f"{ch.ma}: {u.get('ghi_chu') or u['trang_thai']}"
        v.ghi_chu = f"{v.ghi_chu} | {ghi}" if v.ghi_chu else ghi
        v.cap_nhat_luc = luc
    ch.phan_tich, ch.loi_phan_tich = a, None
    ch.trang_thai, ch.cap_nhat_luc = "DA_PHAN_TICH", luc


def phan_tich(ch_id: int, db=None, goi=None):
    """Chạy phân tích (luồng nền). `goi` thay _goi_claude khi test."""
    rieng = db is None
    db = db or SessionLocal()
    try:
        ch = db.get(HopCuocHop, ch_id)
        doans = db.query(HopDoanGhi).filter(HopDoanGhi.cuoc_hop_id == ch_id).all()
        ban = ban_chep_loi(ch, doans)
        mo = [{"id": v.id, "cong_viec": v.noi_dung, "phu_trach": v.phu_trach, "han": v.han.isoformat() if v.han else "",
               "trang_thai": v.trang_thai}
              for v in db.query(HopViec).filter(HopViec.ma_du_an == ch.ma_du_an, HopViec.trang_thai != "Hoàn thành",
                                                or_(HopViec.cuoc_hop_id.is_(None), HopViec.cuoc_hop_id != ch_id))
              .order_by(HopViec.id).limit(150)]
        try:
            a = (goi or _goi_claude)(*loi_nhac(ch, ban[:200000], mo))
            ap_dung_phan_tich(db, ch, a)
            db.commit()
            xep_drive(ch_id, bien_ban=True)
        except Exception as e:                                             # noqa: BLE001
            ch.trang_thai = "DA_PHAN_TICH" if ch.phan_tich else "SAN_SANG"
            ch.loi_phan_tich = str(e)[:500]
        db.commit()
    finally:
        _dang_phan_tich.discard(ch_id)
        if rieng:
            db.close()


def chay_phan_tich_nen(ch_id: int) -> bool:
    if ch_id in _dang_phan_tich:
        return False
    _dang_phan_tich.add(ch_id)
    threading.Thread(target=phan_tich, args=(ch_id,), name=f"hop-ai-{ch_id}", daemon=True).start()
    return True

# ---------------------------------------------------------------- biên bản

_LOGO = os.path.join(os.path.dirname(__file__), "assets", "sv_logo.jpg")


def _logo_uri() -> str:
    try:
        with open(_LOGO, "rb") as f:
            return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()
    except OSError:
        return ""


def _vn(d) -> str:
    if isinstance(d, (date, datetime)):
        return d.strftime("%d/%m/%Y")
    s = str(d or "")
    return f"{s[8:10]}/{s[5:7]}/{s[:4]}" if re.match(r"^\d{4}-\d{2}-\d{2}", s) else s


def bien_ban_html(ch: HopCuocHop, viec: list[HopViec], tron_trang: bool = True) -> str:
    a = ch.phan_tich or {}
    e = lambda v: escape(str(v or ""))                                         # noqa: E731
    td = lambda v: f'<td style="border:1px solid #888;padding:5px;vertical-align:top">{e(v)}</td>'  # noqa: E731

    def bang(dau, dong):
        if not dong:
            return "<p>Không có.</p>"
        th = "".join(f'<th style="border:1px solid #888;padding:5px;background:#EEF1F5;text-align:left">{h}</th>' for h in dau)
        return f'<table style="width:100%;border-collapse:collapse;margin:6px 0 12px"><tr>{th}</tr>{"".join(dong)}</table>'

    def tieu_de(t):
        return f'<h3 style="font-size:14pt;margin:16px 0 6px">{t}</h3>'

    nd = "".join(f'<p style="margin:6px 0"><b>{i}. {e(x.get("chu_de"))}</b><br>{e(x.get("trao_doi"))}'
                 + (f'<br><i>Kết luận:</i> {e(x.get("ket_luan"))}' if x.get("ket_luan") else "") + "</p>"
                 for i, x in enumerate([x for x in a.get("noi_dung") or [] if isinstance(x, dict)], 1)) or "<p>Không có.</p>"
    yc = bang(["STT", "Nội dung", "Mức độ", "Ghi chú"],
              [f"<tr>{td(i)}{td(x.get('noi_dung'))}{td(x.get('muc_do'))}{td(x.get('ghi_chu'))}</tr>"
               for i, x in enumerate([x for x in a.get("yeu_cau_khach_hang") or [] if isinstance(x, dict)], 1)])
    qd = "".join(f"<li>{e(x)}</li>" for x in a.get("quyet_dinh") or [] if x)
    kh = bang(["STT", "Công việc", "Bên", "Phụ trách", "Hạn", "Ưu tiên"],
              [f"<tr>{td(i)}{td(v.noi_dung)}{td(v.ben)}{td(v.phu_trach)}{td(_vn(v.han))}{td(v.uu_tien)}</tr>"
               for i, v in enumerate(viec, 1)])
    vm = bang(["STT", "Nội dung", "Bên làm rõ"],
              [f"<tr>{td(i)}{td(x.get('noi_dung'))}{td(x.get('ben_lam_ro'))}</tr>"
               for i, x in enumerate([x for x in a.get("van_de_mo") or [] if isinstance(x, dict)], 1)])
    tiep = a.get("cuoc_hop_tiep") if isinstance(a.get("cuoc_hop_tiep"), dict) else {}
    nx = (f"<p>{e(tiep.get('thoi_gian'))} {e(tiep.get('noi_dung'))}</p>"
          if (tiep.get("thoi_gian") or tiep.get("noi_dung")) else "<p>Sẽ thông báo sau.</p>")
    kh_ten = ch.ten_khach_hang or "Khách hàng"
    logo = _logo_uri()
    than = f"""<table style="width:100%;border-collapse:collapse"><tr>
<td style="width:115px;vertical-align:middle">{f'<img src="{logo}" alt="SVWS" width="105" height="67">' if logo else ''}</td>
<td style="vertical-align:middle;font-size:10.5pt"><b>{e(settings.cong_ty_ten)}</b><br>{e(settings.cong_ty_dia_chi)}</td>
<td style="text-align:right;vertical-align:middle;font-size:10.5pt;white-space:nowrap">Số: <b>{e(ch.ma)}</b></td></tr></table>
<h1 style="text-align:center;font-size:17pt;margin:18px 0 4px">BIÊN BẢN HỌP</h1>
<p style="text-align:center;margin:0 0 12px"><b>{e(ch.tieu_de)}</b><br>Dự án: {e(ch.ten_du_an)} ({e(ch.ma_du_an)})</p>
<p style="margin:4px 0"><b>Thời gian:</b> {e(ch.gio)} ngày {e(_vn(ch.ngay))}. <b>Địa điểm:</b> {e(ch.dia_diem)}. <b>Chủ trì:</b> {e(ch.chu_tri)}.</p>
{tieu_de('I. THÀNH PHẦN THAM DỰ')}<p style="margin:4px 0"><b>{e(kh_ten)}:</b> {e(ch.tp_khach_hang)}</p>
<p style="margin:4px 0"><b>SVWS:</b> {e(ch.tp_svws)}</p>
{tieu_de('II. TÓM TẮT')}<p>{e(a.get('tom_tat'))}</p>
{tieu_de('III. NỘI DUNG TRAO ĐỔI')}{nd}
{tieu_de('IV. YÊU CẦU CỦA KHÁCH HÀNG')}{yc}
{tieu_de('V. CÁC NỘI DUNG ĐÃ THỐNG NHẤT')}{f'<ul style="margin:4px 0">{qd}</ul>' if qd else '<p>Không có.</p>'}
{tieu_de('VI. KẾ HOẠCH THỰC HIỆN')}{kh}
{tieu_de('VII. VẤN ĐỀ CẦN LÀM RÕ')}{vm}
{tieu_de('VIII. CUỘC HỌP TIẾP THEO')}{nx}
<p style="margin-top:14px">Biên bản được lập tại cuộc họp; các bên thống nhất các nội dung nêu trên.</p>
<table style="width:100%;border-collapse:collapse;margin-top:16px"><tr>
<td style="text-align:center;width:50%"><b>ĐẠI DIỆN {e(kh_ten.upper())}</b><br><br><br><br><br></td>
<td style="text-align:center"><b>ĐẠI DIỆN SVWS</b><br><br><br><br><br></td></tr></table>"""
    if not tron_trang:
        return than
    return (f'<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><title>{e(ch.ma)}</title></head>'
            f'<body style="font-family:\'Times New Roman\',serif;font-size:13pt;line-height:1.45;max-width:800px;'
            f'margin:24px auto;padding:0 16px">{than}</body></html>')


def bien_ban_text(ch: HopCuocHop, viec: list[HopViec]) -> str:
    a = ch.phan_tich or {}
    L = [f"BIÊN BẢN HỌP {ch.ma}", ch.tieu_de or "", f"Dự án: {ch.ten_du_an or ''} ({ch.ma_du_an})",
         f"Thời gian: {ch.gio or ''} ngày {_vn(ch.ngay)} – Địa điểm: {ch.dia_diem or ''} – Chủ trì: {ch.chu_tri or ''}",
         f"Thành phần {ch.ten_khach_hang or 'khách hàng'}: {ch.tp_khach_hang or ''}", f"Thành phần SVWS: {ch.tp_svws or ''}",
         "", "TÓM TẮT", a.get("tom_tat") or "", "", "NỘI DUNG TRAO ĐỔI"]
    for i, x in enumerate([x for x in a.get("noi_dung") or [] if isinstance(x, dict)], 1):
        L.append(f"{i}. {x.get('chu_de', '')}: {x.get('trao_doi', '')}"
                 + (f" Kết luận: {x['ket_luan']}" if x.get("ket_luan") else ""))
    L += ["", "CÁC NỘI DUNG ĐÃ THỐNG NHẤT"] + [f"- {x}" for x in a.get("quyet_dinh") or [] if x]
    L += ["", "KẾ HOẠCH THỰC HIỆN"] + [f"{i}. {v.noi_dung} – {v.ben}" + (f" – {v.phu_trach}" if v.phu_trach else "")
                                        + (f" – hạn {_vn(v.han)}" if v.han else "") for i, v in enumerate(viec, 1)]
    L += ["", "VẤN ĐỀ CẦN LÀM RÕ"] + [f"{i}. {x.get('noi_dung', '')}"
                                      for i, x in enumerate([x for x in a.get("van_de_mo") or [] if isinstance(x, dict)], 1)]
    return "\n".join(L)

# ---------------------------------------------------------------- ☁ Google Drive: thư mục riêng mỗi cuộc họp
# <DRIVE_BIEN_BAN_FOLDER_ID>/<mã dự án>/<mã MOM - tiêu đề>/  ← tệp ghi âm GỘP cả buổi (mp3) + biên bản (Google Docs).
# B2/R2 vẫn là kho chính; Drive là bản sao để xem / nghe / chia sẻ. Tự đồng bộ: ghi âm khi các đoạn đã chép lời xong
# (có đoạn mới → gộp lại, tệp cũ vào Thùng rác); biên bản sau mỗi lần phân tích. Lỗi Drive không chặn việc khác.

_qd: "queue.Queue[tuple[int, bool]]" = queue.Queue()
_worker_d: threading.Thread | None = None
_dang_drive: set[int] = set()


def drive_bat() -> bool:
    from . import drive_gateway
    return bool(settings.drive_bien_ban_folder_id.strip() and drive_gateway._khoa_raw())


def xep_drive(ch_id: int, bien_ban: bool = False):
    """Đưa một cuộc họp vào hàng đợi đồng bộ Drive (không bật nếu chưa cấu hình)."""
    global _worker_d
    if not drive_bat():
        return
    _dang_drive.add(int(ch_id))
    _qd.put((int(ch_id), bool(bien_ban)))
    with _khoa:
        if _worker_d is None or not _worker_d.is_alive():
            _worker_d = threading.Thread(target=_chay_drive, name="hop-drive", daemon=True)
            _worker_d.start()


def _chay_drive():
    while True:
        ch_id, bb = _qd.get()
        try:
            dong_bo_drive(ch_id, bien_ban=bb)
        except Exception as e:                                             # noqa: BLE001
            print(f"[HOP_DRIVE] cuộc họp {ch_id}: {type(e).__name__}: {e}")
        finally:
            if _qd.empty():
                _dang_drive.clear()
            _qd.task_done()


def ghep_ghi_am(doans: list[HopDoanGhi]) -> tuple[bytes, str, str]:
    """Gộp các đoạn thành MỘT tệp mp3 mono 32 kbps (~14 MB / giờ). Không có ffmpeg: 1 đoạn → gửi nguyên tệp."""
    import subprocess
    import tempfile
    ds = sorted(doans, key=lambda d: d.thu_tu)
    if not stt_gateway.co_ffmpeg():
        if len(ds) == 1:
            d = ds[0]
            duoi = stt_gateway._duoi(d.ten_tep, d.mime)
            return luu_tru.doc(d.tep), duoi, d.mime or f"audio/{duoi}"
        raise RuntimeError("Máy chủ chưa có ffmpeg để gộp các đoạn ghi âm")
    with tempfile.TemporaryDirectory() as td:
        vao = []
        for d in ds:
            p = os.path.join(td, f"{d.thu_tu:04d}.{stt_gateway._duoi(d.ten_tep, d.mime)}")
            with open(p, "wb") as f:
                f.write(luu_tru.doc(d.tep))
            vao.append(p)
        ra = os.path.join(td, "gop.mp3")
        lenh = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
        for p in vao:
            lenh += ["-i", p]
        lenh += ["-filter_complex", "".join(f"[{i}:a]" for i in range(len(vao))) + f"concat=n={len(vao)}:v=0:a=1[a]",
                 "-map", "[a]", "-ac", "1", "-ar", "16000", "-b:a", "32k", ra]
        r = subprocess.run(lenh, capture_output=True, timeout=1800)
        if r.returncode != 0 or not os.path.exists(ra):
            raise RuntimeError("Không gộp được ghi âm: " + r.stderr.decode("utf-8", "replace")[-200:])
        with open(ra, "rb") as f:
            return f.read(), "mp3", "audio/mpeg"


def _ten_thu_muc(ch: HopCuocHop) -> str:
    return f"{ch.ma} - {ch.tieu_de}" if ch.tieu_de else ch.ma


def dong_bo_drive(ch_id: int, bien_ban: bool = False, db=None, dg=None):
    """Đồng bộ một cuộc họp lên Drive: thư mục riêng → ghi âm gộp (khi số đoạn đổi) → biên bản (nếu bien_ban).
    `dg` thay app.drive_gateway khi test."""
    from . import drive_gateway
    dg = dg or drive_gateway
    rieng = db is None
    db = db or SessionLocal()
    try:
        ch = db.get(HopCuocHop, ch_id)
        if ch is None:
            return
        try:
            goc = settings.drive_bien_ban_folder_id.strip()
            if not goc:
                raise RuntimeError("Chưa cấu hình DRIVE_BIEN_BAN_FOLDER_ID")
            if not ch.drive_thu_muc_id:
                ch.drive_thu_muc_id = dg.tim_hoac_tao_thu_muc(_ten_thu_muc(ch), dg.tim_hoac_tao_thu_muc(ch.ma_du_an, goc))
                db.commit()
            doans = db.query(HopDoanGhi).filter(HopDoanGhi.cuoc_hop_id == ch_id).all()
            if doans and ch.drive_ghi_am_doan != len(doans):
                data, duoi, mime = ghep_ghi_am(doans)
                giay = sum(int(d.thoi_luong_giay or 0) for d in doans)
                ten = f"{ch.ma} - Ghi âm {giay // 3600}h{giay // 60 % 60:02d}.{duoi}"
                fid = dg.tai_len_lon(data, ten, ch.drive_thu_muc_id, mime,
                                     mo_ta=f"Ghi âm cuộc họp {ch.ma} ({len(doans)} đoạn) — svws-app /hop")
                cu, ch.drive_ghi_am_id, ch.drive_ghi_am_doan = ch.drive_ghi_am_id, fid, len(doans)
                db.commit()
                if cu:
                    try:
                        dg.bo_vao_thung_rac(cu)
                    except Exception:                                      # noqa: BLE001
                        pass
            if bien_ban and ch.phan_tich:
                viec = db.query(HopViec).filter(HopViec.cuoc_hop_id == ch_id).order_by(HopViec.id).all()
                ten = f"{ch.ma} - Biên bản - {ch.tieu_de or ''}".strip(" -")
                fid = dg.tai_len_google_doc(bien_ban_html(ch, viec), ten, ch.drive_thu_muc_id,
                                            mo_ta=f"Biên bản họp {ch.ma} — svws-app /hop")
                cu, ch.drive_file_id = ch.drive_file_id, fid
                db.commit()
                if cu:
                    try:
                        dg.bo_vao_thung_rac(cu)
                    except Exception:                                      # noqa: BLE001
                        pass
            ch.drive_loi, ch.drive_luc = None, gio_hien_tai()
        except Exception as e:                                             # noqa: BLE001
            db.rollback()
            ch = db.get(HopCuocHop, ch_id)
            ch.drive_loi = str(e)[:500]
        db.commit()
    finally:
        if rieng:
            db.close()


def can_dong_bo_ghi_am(db, ch: HopCuocHop) -> bool:
    """Ghi âm sẵn sàng đưa lên Drive: đã thôi ghi, không còn đoạn chờ, số đoạn khác lần gộp trước."""
    if ch is None or ch.trang_thai == "DANG_GHI":
        return False
    ds = db.query(HopDoanGhi).filter(HopDoanGhi.cuoc_hop_id == ch.id).all()
    return bool(ds) and not any(d.trang_thai in ("CHO", "DANG") for d in ds) and ch.drive_ghi_am_doan != len(ds)
