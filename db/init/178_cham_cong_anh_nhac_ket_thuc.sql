-- 178: ⏰ Nhắc «chưa nhận ảnh kết thúc» (anh Hiếu 04/12/2026): phiên chấm công ảnh quá giờ dự kiến xong 30 phút mà
--   chưa có ảnh kết thúc → máy chủ nhắn Google Chat RIÊNG cho nhân viên (không báo quản lý), mỗi phiên 1 lần.
ALTER TABLE cham_cong_anh ADD COLUMN IF NOT EXISTS nhac_ket_thuc_luc TIMESTAMP;
