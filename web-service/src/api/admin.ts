// API quản trị (chỉ admin): tài khoản (/api/v1/accounts), robot (/api/v1/devices), nhà cung cấp AI (/api/v1/providers).
// Mọi lời gọi đi qua apiFetch: tự gắn token, gặp 401 thì refresh 1 lần.
import type { Role } from '@/api/auth'
import { apiFetch } from '@/stores/auth'

export interface Device {
  id: number
  name: string
  description: string
  is_active: boolean
  created_at: string
  /** Mã 8 ký tự phụ huynh nhập để ghép robot với con */
  pair_code: string | null
  /** Biệt danh của bé đang dùng robot (null = chưa ghép) */
  student_nickname: string | null
  /** Đã cấp token (backend không bao giờ trả lại token) */
  has_token: boolean
  /** Lần cuối robot gọi API bằng token (cảnh báo / log câu hỏi / nhịp tim 60 giây) */
  last_seen_at: string | null
  /** Robot tự đăng ký lúc bật máy (hiện mã QR trên màn hình), không do admin tạo tay */
  self_registered: boolean
}

export interface DevicePayload {
  name: string
  description: string
  is_active: boolean
}

export interface Provider {
  id: number
  name: string
  base_url: string
  model: string
  is_active: boolean
  config: Record<string, unknown>
}

export interface ProviderPayload {
  name: string
  base_url: string
  model: string
  /** Bắt buộc mỗi lần lưu: backend không bao giờ trả khóa cũ về */
  api_key: string
  is_active: boolean
}

export class AdminApiError extends Error {}

const STATUS_MESSAGE: Record<number, string> = {
  401: 'Phiên đăng nhập đã hết, vui lòng đăng nhập lại',
  403: 'Tài khoản của bạn không có quyền quản trị',
  404: 'Không tìm thấy bản ghi (có thể đã bị xóa)',
  409: 'Bị trùng hoặc vi phạm ràng buộc — chỉ được bật 1 nhà cung cấp AI cùng lúc',
  502: 'Không kết nối được nhà cung cấp AI — kiểm tra URL, model và khóa API',
  503: 'Máy chủ chưa sẵn sàng, thử lại sau ít phút',
}

export async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await apiFetch(url, {
      method,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new AdminApiError('Không kết nối được máy chủ. Kiểm tra backend đã bật chưa.')
  }
  if (res.ok) return res.json() as Promise<T>
  if (res.status === 422) throw new AdminApiError('Dữ liệu chưa hợp lệ — kiểm tra lại các ô')
  // Lỗi nghiệp vụ của backend có kèm "code" và câu tiếng Việt cụ thể (vd "Tài khoản đã tồn tại") → hiện nguyên văn
  let detail: unknown
  try {
    const data = await res.json()
    if (data?.code && typeof data.detail === 'string') detail = data.detail
  } catch {
    /* không phải JSON */
  }
  if (typeof detail === 'string' && [400, 409].includes(res.status)) throw new AdminApiError(detail)
  throw new AdminApiError(STATUS_MESSAGE[res.status] ?? `Có lỗi xảy ra (mã ${res.status})`)
}

export const listDevices = () => request<Device[]>('GET', '/api/v1/devices?limit=100')
export const createDevice = (data: DevicePayload) => request<Device>('POST', '/api/v1/devices', data)
export const updateDevice = (id: number, data: DevicePayload) => request<Device>('PUT', `/api/v1/devices/${id}`, data)
export const deleteDevice = (id: number) => request('DELETE', `/api/v1/devices/${id}`)
export const issueDeviceToken = (id: number) =>
  request<{ device_id: number; token: string }>('POST', `/api/v1/devices/${id}/token`)
export const revokeDeviceToken = (id: number) => request('DELETE', `/api/v1/devices/${id}/token`)

export const listProviders = () => request<Provider[]>('GET', '/api/v1/providers?limit=100')
export const createProvider = (data: ProviderPayload) =>
  request<Provider>('POST', '/api/v1/providers', { ...data, config: {} })
export const updateProvider = (id: number, data: ProviderPayload, config: Record<string, unknown>) =>
  request<Provider>('PUT', `/api/v1/providers/${id}`, { ...data, config })
export const deleteProvider = (id: number) => request('DELETE', `/api/v1/providers/${id}`)
export const testProvider = (id: number) => request<{ status: string }>('POST', `/api/v1/providers/${id}/test`)

// ── Tài khoản đăng nhập (admin tạo thay cho tự đăng ký) ─────────────────────
export interface Account {
  id: number
  username: string
  role: Role
  is_active: boolean
}

export const listAccounts = () => request<Account[]>('GET', '/api/v1/accounts?limit=100')
export const createAccount = (data: { username: string; password: string; role: Role }) =>
  request<Account>('POST', '/api/v1/accounts', data)
export const updateAccount = (id: number, data: { role: Role; is_active: boolean }) =>
  request<Account>('PUT', `/api/v1/accounts/${id}`, data)

// ── Mã mời giáo viên (/api/v1/invites): admin tạo link, giáo viên tự đặt tên + mật khẩu ──
export interface Invite {
  id: number
  note: string
  created_at: string
  expires_at: string
  used_at: string | null
  used_by_username: string | null
  status: 'active' | 'used' | 'expired'
}

export const listInvites = () => request<Invite[]>('GET', '/api/v1/invites')
/** Mã rõ (code) chỉ trả về một lần lúc tạo */
export const createInvite = (note: string, days: number) =>
  request<Invite & { code: string }>('POST', '/api/v1/invites', { note, days })
export const deleteInvite = (id: number) => request('DELETE', `/api/v1/invites/${id}`)
