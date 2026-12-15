// Gọi API đăng nhập của backend (/api/v1/auth). Không lưu trạng thái ở đây — xem stores/auth.ts.
export type Role = 'admin' | 'giao_vien' | 'phu_huynh'

export interface Tokens {
  access_token: string
  refresh_token: string
  token_type: string
}

export interface Me {
  id: number
  username: string
  role: Role
}

export const ROLE_LABEL: Record<Role, string> = {
  admin: 'Quản trị viên',
  giao_vien: 'Giáo viên',
  phu_huynh: 'Phụ huynh',
}

/** Lỗi đã đổi sang câu tiếng Việt để hiện cho người dùng. */
export class AuthError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message)
  }
}

const NETWORK_ERROR = 'Không kết nối được máy chủ. Kiểm tra backend đã bật chưa.'

async function toAuthError(res: Response): Promise<AuthError> {
  let code = ''
  try {
    code = (await res.json())?.code ?? ''
  } catch {
    // Không phải JSON (vd proxy của Vite trả lỗi khi backend tắt)
  }
  if (res.status === 401) return new AuthError('Tên đăng nhập hoặc mật khẩu không đúng', 401)
  if (res.status === 400 && code === 'invalid')
    return new AuthError('Link mời không hợp lệ, đã được dùng hoặc đã hết hạn. Hãy xin admin link mới.', 400)
  if (res.status === 409) return new AuthError('Tên đăng nhập này đã có người dùng, hãy chọn tên khác', 409)
  if (res.status === 403) return new AuthError('Đăng ký đang tắt, hãy liên hệ nhà trường để được cấp tài khoản', 403)
  if (res.status === 422) return new AuthError('Vui lòng nhập đủ tên đăng nhập và mật khẩu', 422)
  if (res.status === 503 && code === 'unavailable')
    return new AuthError('Hệ thống đăng nhập chưa sẵn sàng, liên hệ nhóm BE', 503)
  if (res.status === 503) return new AuthError('Máy chủ chưa sẵn sàng, thử lại sau ít phút', 503)
  return new AuthError(NETWORK_ERROR, res.status)
}

async function post<T>(url: string, body: unknown, accessToken?: string): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}),
      },
      body: JSON.stringify(body),
    })
  } catch {
    throw new AuthError(NETWORK_ERROR, 0)
  }
  if (!res.ok) throw await toAuthError(res)
  return res.json() as Promise<T>
}

export function loginRequest(username: string, password: string): Promise<Tokens> {
  return post<Tokens>('/api/v1/auth/login', { username, password })
}

/** Tự đăng ký, trả token như đăng nhập. Có mã mời giáo viên -> giáo viên; không có -> phụ huynh. */
export function registerRequest(username: string, password: string, inviteCode?: string): Promise<Tokens> {
  return post<Tokens>('/api/v1/auth/register', { username, password, ...(inviteCode ? { invite_code: inviteCode } : {}) })
}

/** Kiểm tra link mời giáo viên còn dùng được không (không cần đăng nhập) */
export async function checkInvite(code: string): Promise<boolean> {
  try {
    const res = await fetch(`/api/v1/invites/check?code=${encodeURIComponent(code)}`)
    if (!res.ok) return false
    const body = await res.json()
    return Boolean((body?.data ?? body)?.valid)
  } catch {
    return false
  }
}

export function refreshRequest(refreshToken: string): Promise<Tokens> {
  return post<Tokens>('/api/v1/auth/refresh', { refresh_token: refreshToken })
}

export function logoutRequest(accessToken: string): Promise<unknown> {
  return post('/api/v1/auth/logout', {}, accessToken)
}

export async function meRequest(accessToken: string): Promise<Me> {
  let res: Response
  try {
    res = await fetch('/api/v1/auth/me', { headers: { Authorization: `Bearer ${accessToken}` } })
  } catch {
    throw new AuthError(NETWORK_ERROR, 0)
  }
  if (!res.ok) throw await toAuthError(res)
  return res.json() as Promise<Me>
}
