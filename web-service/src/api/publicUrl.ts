// Địa chỉ dashboard để gửi cho người khác (mã QR robot, link mời giáo viên).
// Đang mở bằng localhost thì máy khác không vào được: dùng địa chỉ Wi-Fi của máy (vite.config.ts tính sẵn).
const LOCAL = ['localhost', '127.0.0.1', '[::1]']

export function publicBaseUrl(): string {
  return LOCAL.includes(location.hostname) ? import.meta.env.VITE_LAN_URL || location.origin : location.origin
}

/** true nếu link chỉ mở được trên chính máy này (không tìm thấy địa chỉ Wi-Fi) */
export function isLocalOnly(url: string): boolean {
  return LOCAL.includes(new URL(url).hostname)
}
