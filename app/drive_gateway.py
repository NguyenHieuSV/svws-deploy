"""☁ Google Drive — chép ảnh chấm công lên Drive dùng chung (anh Hiếu 30/11/2026).

B2 (app/luu_tru.py) vẫn là kho CHÍNH; Drive là BẢN SAO để anh Hiếu xem / tải theo thư mục.
Xác thực bằng Service Account (JWT, không thêm thư viện): DRIVE_SERVICE_ACCOUNT, bỏ trống → dùng chung
GCHAT_SERVICE_ACCOUNT. Thư mục gốc = DRIVE_CHAM_CONG_FOLDER_ID (thư mục trong một Shared Drive mà Service Account
là thành viên «Content manager»). Thiếu cấu hình → dang_bat() = False, mọi thứ khác chạy như cũ.
"""
import json
import time
import urllib.parse
import urllib.request
import uuid

from .config import settings

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_SCOPE = "https://www.googleapis.com/auth/drive"
_API = "https://www.googleapis.com/drive/v3/files"
_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
_FOLDER = "application/vnd.google-apps.folder"
_token = {}
_thu_muc_cache: dict[tuple[str, str], str] = {}


def thu_muc_goc() -> str:
    return (settings.drive_cham_cong_folder_id or "").strip()


def _khoa_raw() -> str:
    return (settings.drive_service_account or settings.gchat_service_account or "").strip()


def dang_bat() -> bool:
    return bool(thu_muc_goc() and _khoa_raw())


def _khoa() -> dict:
    raw = _khoa_raw()
    if not raw:
        raise RuntimeError("Chưa điền DRIVE_SERVICE_ACCOUNT / GCHAT_SERVICE_ACCOUNT (nội dung file JSON key).")
    try:
        k = json.loads(raw)
    except json.JSONDecodeError:
        raise RuntimeError("Khóa Service Account không phải JSON hợp lệ — dán NGUYÊN nội dung file .json.")
    if not k.get("client_email") or not k.get("private_key"):
        raise RuntimeError("File JSON thiếu client_email hoặc private_key.")
    if "\\n" in k["private_key"] and "\n" not in k["private_key"]:
        k["private_key"] = k["private_key"].replace("\\n", "\n")
    return k


def email_service_account() -> str | None:
    try:
        return _khoa()["client_email"]
    except Exception:                                   # noqa: BLE001
        return None


def _lay_token() -> str:
    if _token.get("v") and _token.get("het_han", 0) - time.time() > 60:
        return _token["v"]
    import jwt
    k = _khoa()
    now = int(time.time())
    assertion = jwt.encode({"iss": k["client_email"], "scope": _SCOPE, "aud": _TOKEN_URL, "iat": now, "exp": now + 3600},
                           k["private_key"], algorithm="RS256")
    body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                   "assertion": assertion}).encode()
    req = urllib.request.Request(_TOKEN_URL, data=body, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.loads(r.read().decode())
    _token.update(v=d["access_token"], het_han=time.time() + int(d.get("expires_in", 3600)))
    return _token["v"]


def _goi(url: str, data: bytes | None = None, method: str = "GET", content_type: str | None = None) -> dict:
    h = {"Authorization": "Bearer " + _lay_token()}
    if content_type:
        h["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        chi_tiet = e.read().decode("utf-8", "replace")[:300]
        if e.code == 404:
            raise RuntimeError("Drive báo 404 — sai DRIVE_CHAM_CONG_FOLDER_ID hoặc Service Account chưa được "
                               "thêm vào Shared Drive / thư mục") from e
        if e.code == 403:
            raise RuntimeError(f"Drive từ chối (403) — kiểm tra đã bật Google Drive API và quyền "
                               f"«Content manager» của Service Account. {chi_tiet}") from e
        raise RuntimeError(f"Drive lỗi HTTP {e.code}: {chi_tiet}") from e


def _ten_an_toan(s: str, toi_da: int = 120) -> str:
    s = "".join("_" if c in '/\\:*?"<>|\r\n\t' else c for c in (s or "")).strip(" .")
    return (s or "khong-ten")[:toi_da]


def tim_hoac_tao_thu_muc(ten: str, cha_id: str) -> str:
    ten = _ten_an_toan(ten)
    key = (cha_id, ten)
    if key in _thu_muc_cache:
        return _thu_muc_cache[key]
    q = (f"name = '{ten.replace(chr(92), chr(92) * 2).replace(chr(39), chr(92) + chr(39))}' and "
         f"'{cha_id}' in parents and mimeType = '{_FOLDER}' and trashed = false")
    url = _API + "?" + urllib.parse.urlencode({"q": q, "fields": "files(id)", "pageSize": 1, "corpora": "allDrives",
                                               "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"})
    f = _goi(url).get("files") or []
    if f:
        fid = f[0]["id"]
    else:
        meta = json.dumps({"name": ten, "mimeType": _FOLDER, "parents": [cha_id]}).encode()
        fid = _goi(_API + "?supportsAllDrives=true&fields=id", meta, "POST", "application/json; charset=UTF-8")["id"]
    _thu_muc_cache[key] = fid
    return fid


def tai_len(data: bytes, ten_file: str, cha_id: str, mime: str = "image/jpeg", mo_ta: str = "") -> str:
    """Tải 1 tệp lên thư mục `cha_id` (hỗ trợ Shared Drive). Trả về file id."""
    ranh_gioi = "svws" + uuid.uuid4().hex
    meta = json.dumps({"name": _ten_an_toan(ten_file, 200), "parents": [cha_id], "description": mo_ta[:2000]})
    body = (f"--{ranh_gioi}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{ranh_gioi}\r\nContent-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{ranh_gioi}--\r\n".encode()
    return _goi(_UPLOAD + "?uploadType=multipart&supportsAllDrives=true&fields=id", body, "POST",
                f"multipart/related; boundary={ranh_gioi}")["id"]


def tai_len_google_doc(html: str, ten: str, cha_id: str, mo_ta: str = "") -> str:
    """🎙 mig 177: tải một trang HTML lên và để Drive CHUYỂN thành Google Docs (biên bản họp). Trả về file id."""
    ranh_gioi = "svws" + uuid.uuid4().hex
    meta = json.dumps({"name": _ten_an_toan(ten, 200), "parents": [cha_id], "description": mo_ta[:2000],
                       "mimeType": "application/vnd.google-apps.document"})
    body = (f"--{ranh_gioi}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{ranh_gioi}\r\nContent-Type: text/html; charset=UTF-8\r\n\r\n").encode() + html.encode("utf-8") \
        + f"\r\n--{ranh_gioi}--\r\n".encode()
    return _goi(_UPLOAD + "?uploadType=multipart&supportsAllDrives=true&fields=id", body, "POST",
                f"multipart/related; boundary={ranh_gioi}")["id"]


def tai_len_lon(data: bytes, ten_file: str, cha_id: str, mime: str = "audio/mpeg", mo_ta: str = "") -> str:
    """🎙 mig 177: tải tệp LỚN (ghi âm cả buổi, > 5 MB) bằng resumable upload — multipart chỉ nhận ≤ 5 MB. Trả về file id."""
    meta = json.dumps({"name": _ten_an_toan(ten_file, 200), "parents": [cha_id], "description": mo_ta[:2000]}).encode()
    req = urllib.request.Request(
        _UPLOAD + "?uploadType=resumable&supportsAllDrives=true&fields=id", data=meta, method="POST",
        headers={"Authorization": "Bearer " + _lay_token(), "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Type": mime, "X-Upload-Content-Length": str(len(data))})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            vi_tri = r.headers.get("Location")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Drive lỗi HTTP {e.code} khi mở phiên tải: {e.read().decode('utf-8', 'replace')[:300]}") from e
    if not vi_tri:
        raise RuntimeError("Drive không trả địa chỉ tải lên (resumable)")
    req = urllib.request.Request(vi_tri, data=data, method="PUT", headers={"Content-Type": mime})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.loads(r.read().decode() or "{}")["id"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Drive lỗi HTTP {e.code} khi tải tệp: {e.read().decode('utf-8', 'replace')[:300]}") from e


def link_google_doc(file_id: str | None) -> str | None:
    return f"https://docs.google.com/document/d/{file_id}/edit" if file_id else None


def bo_vao_thung_rac(file_id: str):
    """Chuyển tệp vào Thùng rác của Shared Drive (khôi phục được 30 ngày) — dùng khi CEO hủy phiên."""
    _goi(f"{_API}/{urllib.parse.quote(file_id)}?supportsAllDrives=true&fields=id",
         json.dumps({"trashed": True}).encode(), "PATCH", "application/json; charset=UTF-8")


def link_tep(file_id: str | None) -> str | None:
    return f"https://drive.google.com/file/d/{file_id}/view" if file_id else None


def link_thu_muc(folder_id: str | None) -> str | None:
    return f"https://drive.google.com/drive/folders/{folder_id}" if folder_id else None
