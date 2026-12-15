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
