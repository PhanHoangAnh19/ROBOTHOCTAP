// API gắn phụ huynh – con – lớp (/api/v1/students, /classes, /student-events).
// Hồ sơ con chỉ có biệt danh + khối lớp, không tên thật, không ảnh.
import { request } from '@/api/admin'

export interface ClassRef {
  id: number
  name: string
}

export interface Student {
  id: number
  nickname: string
  grade: number
  robot: { id: number; name: string } | null
  classes: ClassRef[]
  created_at: string
}

export interface SchoolClass {
  id: number
  name: string
  join_code: string
  teacher_username: string
  student_count: number
  created_at: string
}

export interface StudentEvent {
  id: number
  timestamp: string
  event_type: string
  category_name: string
  detail: string
  duration_minutes: number
  student_id: number
  student_nickname: string
}

export interface StudentEvents {
  summary: { total_study_minutes: number; posture_warnings: number; attention_warnings: number; ai_interactions: number }
  events: StudentEvent[]
}

type StudentPayload = { nickname: string; grade: number }

export const listStudents = () => request<Student[]>('GET', '/api/v1/students')
export const createStudent = (data: StudentPayload) => request<Student>('POST', '/api/v1/students', data)
export const updateStudent = (id: number, data: StudentPayload) => request<Student>('PUT', `/api/v1/students/${id}`, data)
export const deleteStudent = (id: number) => request('DELETE', `/api/v1/students/${id}`)
export const pairRobot = (id: number, pair_code: string) =>
  request<Student>('POST', `/api/v1/students/${id}/robot`, { pair_code })
export const unpairRobot = (id: number) => request<Student>('DELETE', `/api/v1/students/${id}/robot`)
export const joinClass = (id: number, join_code: string) =>
  request<Student>('POST', `/api/v1/students/${id}/classes`, { join_code })
export const leaveClass = (studentId: number, classId: number) =>
  request('DELETE', `/api/v1/students/${studentId}/classes/${classId}`)

export const listClasses = () => request<SchoolClass[]>('GET', '/api/v1/classes')
export const createClass = (name: string) => request<SchoolClass>('POST', '/api/v1/classes', { name })
export const deleteClass = (id: number) => request('DELETE', `/api/v1/classes/${id}`)
export const renewClassCode = (id: number) => request<SchoolClass>('POST', `/api/v1/classes/${id}/code`)
export const classStudents = (id: number) => request<Student[]>('GET', `/api/v1/classes/${id}/students`)

export const studentEvents = (studentId?: number, limit = 20) =>
  request<StudentEvents>('GET', `/api/v1/student-events?limit=${limit}${studentId ? `&student_id=${studentId}` : ''}`)

// ── Bài tập: giáo viên giao theo lớp, phụ huynh nộp bài làm của con BẰNG CHỮ, giáo viên nhận xét ──
// (brief: dashboard không nhận ảnh, không lưu ảnh → đề bài có thể kèm link tài liệu thay cho ảnh)
export interface Submission {
  student_id: number
  nickname: string
  answer: string
  submitted_at: string
  feedback: string | null
  reviewed_at: string | null
}

export interface Homework {
  id: number
  class_id: number
  class_name: string
  title: string
  description: string
  resource_url: string | null
  due_date: string | null
  created_at: string
  student_count: number
  submissions: Submission[]
}

export type HomeworkStatus = 'todo' | 'submitted' | 'reviewed'

export interface ChildHomework {
  id: number
  class_id: number
  class_name: string
  title: string
  description: string
  resource_url: string | null
  due_date: string | null
  created_at: string
  status: HomeworkStatus
  answer: string
  submitted_at: string | null
  feedback: string | null
  reviewed_at: string | null
}

export type HomeworkPayload = { title: string; description: string; resource_url: string | null; due_date: string | null }

export const listHomework = () => request<Homework[]>('GET', '/api/v1/homework')
export const classHomework = (classId: number) => request<Homework[]>('GET', `/api/v1/classes/${classId}/homework`)
export const createHomework = (classId: number, data: HomeworkPayload) =>
  request<Homework>('POST', `/api/v1/classes/${classId}/homework`, data)
export const deleteHomework = (id: number) => request('DELETE', `/api/v1/homework/${id}`)
export const reviewSubmission = (homeworkId: number, studentId: number, feedback: string) =>
  request<Homework>('PUT', `/api/v1/homework/${homeworkId}/submissions/${studentId}`, { feedback })
export const childHomework = (studentId: number) =>
  request<ChildHomework[]>('GET', `/api/v1/students/${studentId}/homework`)
export const submitHomework = (studentId: number, homeworkId: number, answer: string) =>
  request('PUT', `/api/v1/students/${studentId}/homework/${homeworkId}`, { answer })
export const withdrawHomework = (studentId: number, homeworkId: number) =>
  request('DELETE', `/api/v1/students/${studentId}/homework/${homeworkId}`)

/** "2026-12-15T10:38:38.23+07:00" -> "15/12 10:38" (giờ máy người dùng) */
export function shortDateTime(iso: string): string {
  const d = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

// ── Thống kê cảnh báo của một bé (theo ngày, giờ Việt Nam) ─────────────────
export interface StatCounts {
  neck: number
  shoulder: number
  distance: number
  attention: number
  ai: number
}

export interface ChildStats {
  days: (StatCounts & { day: string })[]
  totals: StatCounts
}

export const childStats = (studentId: number, days = 7) =>
  request<ChildStats>('GET', `/api/v1/students/${studentId}/stats?days=${days}`)

/** "2026-12-20" -> "20/12" */
export const shortDate = (d: string) => d.slice(8, 10) + '/' + d.slice(5, 7)

/** Bài chưa xong và đã quá hạn (so theo ngày, giờ máy người dùng) */
export function isOverdue(due: string | null, done = false): boolean {
  if (!due || done) return false
  const today = new Date()
  const local = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`
  return due < local
}
