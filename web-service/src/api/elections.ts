// API bầu chọn ban cán sự lớp (/api/v1/classes/{id}/elections, /elections, /students/{id}/elections).
// Phiếu kín: giáo viên chỉ thấy số phiếu; phụ huynh thấy phiếu của con mình và kết quả khi đã đóng.
import { request } from '@/api/admin'

export interface Candidate {
  id: number
  nickname: string
}

export interface ElectionPosition {
  id: number
  name: string
  /** null: phụ huynh xem khi cuộc bầu chọn còn mở (chưa công bố kết quả) */
  results: (Candidate & { votes: number })[] | null
  my_vote: number | null
}

export interface Election {
  id: number
  class_id: number
  class_name: string
  title: string
  status: 'open' | 'closed'
  created_at: string
  closed_at: string | null
  voter_count: number
  voted_count: number
  candidates: Candidate[]
  positions: ElectionPosition[]
}

export const DEFAULT_POSITIONS = ['Lớp trưởng', 'Lớp phó học tập', 'Lớp phó văn thể mỹ']

export const classElections = (classId: number) => request<Election[]>('GET', `/api/v1/classes/${classId}/elections`)
export const createElection = (classId: number, title: string, positions: string[]) =>
  request<Election>('POST', `/api/v1/classes/${classId}/elections`, { title, positions })
export const addPosition = (electionId: number, name: string) =>
  request<Election>('POST', `/api/v1/elections/${electionId}/positions`, { name })
export const deletePosition = (electionId: number, positionId: number) =>
  request<Election>('DELETE', `/api/v1/elections/${electionId}/positions/${positionId}`)
export const setElectionOpen = (electionId: number, open: boolean) =>
  request<Election>('POST', `/api/v1/elections/${electionId}/${open ? 'reopen' : 'close'}`)
export const deleteElection = (electionId: number) => request<{ status: string }>('DELETE', `/api/v1/elections/${electionId}`)

export const childElections = (studentId: number) => request<Election[]>('GET', `/api/v1/students/${studentId}/elections`)
export const castVote = (studentId: number, electionId: number, positionId: number, candidateId: number | null) =>
  request<Election>('PUT', `/api/v1/students/${studentId}/elections/${electionId}/votes`, {
    position_id: positionId,
    candidate_id: candidateId,
  })

/** Người dẫn đầu (có thể hòa); rỗng nếu chưa ai được phiếu */
export function leaders(p: ElectionPosition) {
  const top = p.results?.[0]?.votes ?? 0
  return top > 0 ? (p.results ?? []).filter((c) => c.votes === top) : []
}
