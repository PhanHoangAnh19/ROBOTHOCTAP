// API thông báo (/api/v1/announcements): giáo viên gửi cho lớp mình, admin gửi cho tất cả / theo vai trò / một lớp;
// phụ huynh gửi đơn xin nghỉ học / tin nhắn cho giáo viên của lớp con đang học, giáo viên trả lời. Chỉ chữ, không ảnh.
import type { Role } from '@/api/auth'
import { request } from '@/api/admin'

export type AnnouncementCategory = 'nghi_hoc' | 'day_bu' | 'hoc_online' | 'bai_tap' | 'khac' | 'xin_nghi'
/** giao_vien_lop: phụ huynh gửi cho giáo viên của lớp con đang học; rieng: gửi riêng phụ huynh một bé */
export type AnnouncementAudience = 'lop' | 'tat_ca' | 'giao_vien' | 'phu_huynh' | 'giao_vien_lop' | 'rieng'

export interface Announcement {
  id: number
  category: AnnouncementCategory
  audience: AnnouncementAudience
  class_id: number | null
  class_name: string | null
  student_id: number | null
  student_nickname: string | null
  /** Ngày xin nghỉ (YYYY-MM-DD) */
  absent_date: string | null
  title: string
  body: string
  reply: string | null
  replied_at: string | null
  author_name: string
  author_role: Role
  created_at: string
  mine: boolean
  is_read: boolean
  can_reply: boolean
}

export interface AnnouncementPayload {
  category: AnnouncementCategory
  audience: AnnouncementAudience
  class_id: number | null
  student_id?: number | null
  absent_date?: string | null
  title: string
  body: string
}

export const CATEGORY_LABEL: Record<AnnouncementCategory, string> = {
  nghi_hoc: 'Nghỉ học',
  day_bu: 'Dạy bù',
  hoc_online: 'Học online',
  bai_tap: 'Bài tập về nhà',
  khac: 'Thông báo chung',
  xin_nghi: 'Xin nghỉ học',
}

export const AUDIENCE_LABEL: Record<Exclude<AnnouncementAudience, 'lop' | 'giao_vien_lop' | 'rieng'>, string> = {
  tat_ca: 'Tất cả mọi người',
  giao_vien: 'Tất cả giáo viên',
  phu_huynh: 'Tất cả phụ huynh',
}

export const listAnnouncements = (limit = 100) => request<Announcement[]>('GET', `/api/v1/announcements?limit=${limit}`)
export const unreadAnnouncements = () => request<{ unread: number }>('GET', '/api/v1/announcements/unread-count')
export const markAnnouncementsRead = () => request<{ unread: number }>('POST', '/api/v1/announcements/read')
export const createAnnouncement = (data: AnnouncementPayload) => request<Announcement>('POST', '/api/v1/announcements', data)
export const replyAnnouncement = (id: number, reply: string) =>
  request<Announcement>('PUT', `/api/v1/announcements/${id}/reply`, { reply })
export const deleteAnnouncement = (id: number) => request('DELETE', `/api/v1/announcements/${id}`)
