// Số thông báo chưa đọc (hiện trên menu). Hỏi lại backend mỗi phút và mỗi lần chuyển trang.
import { reactive } from 'vue'
import { unreadAnnouncements } from '@/api/announcements'
import { isLoggedIn } from '@/stores/auth'

export const announcements = reactive({ unread: 0 })

export async function refreshUnread() {
  if (!isLoggedIn.value) return
  try {
    announcements.unread = (await unreadAnnouncements()).unread
  } catch {
    // Mất kết nối backend: giữ số cũ, lần sau thử lại
  }
}
