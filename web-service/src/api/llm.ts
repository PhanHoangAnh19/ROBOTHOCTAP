// Log LLM & chi phí token (tuần 5 — task 8).
//
// Nguồn dữ liệu, theo thứ tự ưu tiên:
//   1. GET /llm-logs  — API nhóm BE sẽ làm ở task 5 tuần 5 (hợp đồng ở web-service/README.md).
//                       Có token thật, độ trễ thật, model thật.
//   2. GET /events    — đang có: lấy các câu hỏi AI (GIAI_TOAN / DAY_HOC / THAC_MAC),
//                       token ƯỚC TÍNH từ độ dài văn bản, chưa có độ trễ.
//   3. Không có dữ liệu — khi backend không chạy (không hiển thị số liệu giả).
import { AI_TYPES, parseTimestamp, type RobotEvent } from '@/api/events'
import { splitQA } from '@/utils/stats'

export type LlmStatus = 'ok' | 'offline' | 'error'

export interface LlmLog {
  id: number
  timestamp: string // "YYYY-MM-DD HH:MM:SS"
  mode: string // GIAI_TOAN | DAY_HOC | THAC_MAC
  question: string
  answer: string
  status: LlmStatus
  provider?: string
  model?: string
  input_tokens: number
  output_tokens: number
  image_tokens?: number
  latency_ms?: number | null
  /** Chi phí BE tự tính (nếu có); không có thì web tự tính theo đơn giá */
  cost_usd?: number | null
}

export type LlmSource = 'api' | 'events' | 'offline'

export const MODE_LABEL: Record<string, string> = {
  GIAI_TOAN: 'Giải Toán',
  DAY_HOC: 'Dạy học gợi mở',
  THAC_MAC: 'Giải đáp thắc mắc',
}

/** Ước lượng token tiếng Việt — cùng công thức với ai/prompts/llm_socratic.py (1 từ ≈ 1.6 token) */
export function estimateTokens(text: string): number {
  const words = text.trim().split(/\s+/).filter(Boolean).length
  return Math.ceil(words * 1.6)
}

/** Prompt hệ thống được gửi kèm mỗi lượt hỏi — ước lượng khi chưa có số thật từ BE */
const SYSTEM_PROMPT_TOKENS = 120

const OFFLINE_MARK = '[Chế độ Offline]'

/** Chuyển 1 sự kiện AI trong /events thành log LLM (token ước tính) */
export function logFromEvent(e: RobotEvent): LlmLog {
  const { q, a } = splitQA(e.detail)
  const offline = a.startsWith(OFFLINE_MARK)
  return {
    id: e.id,
    timestamp: e.timestamp,
    mode: e.event_type,
    question: q,
    answer: a,
    status: offline ? 'offline' : 'ok',
    input_tokens: offline ? 0 : SYSTEM_PROMPT_TOKENS + estimateTokens(q),
    output_tokens: offline ? 0 : estimateTokens(a),
    latency_ms: null,
  }
}

export async function fetchLlmLogs(signal?: AbortSignal): Promise<{ logs: LlmLog[]; source: LlmSource }> {
  // 1. API log LLM của BE
  try {
    const res = await fetch('/llm-logs', { signal })
    if (res.ok && res.headers.get('content-type')?.includes('json')) {
      const body = await res.json()
      if (Array.isArray(body?.logs)) return { logs: body.logs, source: 'api' }
    }
  } catch {
    /* chưa có API → thử nguồn tiếp theo */
  }
  // 2. Câu hỏi AI trong /events
  try {
    const res = await fetch('/events', { signal })
    if (res.ok) {
      const body = await res.json()
      const events: RobotEvent[] = body.events ?? []
      return { logs: events.filter((e) => AI_TYPES.includes(e.event_type)).map(logFromEvent), source: 'events' }
    }
  } catch {
    /* backend tắt */
  }
  // 3. Backend tắt → không có số liệu
  return { logs: [], source: 'offline' }
}

export function logDate(l: LlmLog): Date {
  return parseTimestamp(l.timestamp)
}

// ── Đơn giá (USD / 1 triệu token) ─────────────────────────────────────────────
// Giá tham khảo, có thể chỉnh trên trang. Luôn đối chiếu bảng giá chính thức của nhà cung cấp.
export interface Pricing {
  inputPerM: number
  outputPerM: number
  usdToVnd: number
}

export const DEFAULT_PRICING: Pricing = { inputPerM: 0.1, outputPerM: 0.4, usdToVnd: 26000 }

export function costUsd(l: LlmLog, p: Pricing): number {
  if (typeof l.cost_usd === 'number') return l.cost_usd
  const input = l.input_tokens + (l.image_tokens ?? 0)
  return (input * p.inputPerM + l.output_tokens * p.outputPerM) / 1_000_000
}

export const totalTokens = (l: LlmLog) => l.input_tokens + l.output_tokens + (l.image_tokens ?? 0)
