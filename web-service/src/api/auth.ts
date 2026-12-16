// Gọi API đăng nhập (/api/v1/auth), tự refresh token và hàm apiFetch dùng chung.
// Trạng thái phiên lưu ở stores/auth.ts.
import { auth, clearSession, isLoggedIn, saveTokens } from '@/stores/auth'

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

const NETWORK_ERROR = 'Không kết nối được máy chủ'

function toAuthError(res: Response): AuthError {
  if (res.status === 401) return new AuthError('Tên đăng nhập hoặc mật khẩu không đúng', 401)
  if (res.status === 422) return new AuthError('Vui lòng nhập đủ tên đăng nhập và mật khẩu', 422)
  if (res.status === 503) return new AuthError('Hệ thống đăng nhập chưa sẵn sàng, liên hệ nhóm BE', 503)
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
  if (!res.ok) throw toAuthError(res)
  return res.json() as Promise<T>
}

export function loginRequest(username: string, password: string): Promise<Tokens> {
  return post<Tokens>('/api/v1/auth/login', { username, password })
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
  if (!res.ok) throw toAuthError(res)
  return res.json() as Promise<Me>
}

// Refresh token chỉ dùng được 1 lần: nhiều request cùng gặp 401 phải chờ CHUNG một lần refresh,
// nếu không request thứ hai dùng lại token cũ sẽ bị 401 và người dùng bị đăng xuất oan.
let refreshing: Promise<boolean> | null = null

export function refresh(): Promise<boolean> {
  if (!auth.refreshToken) {
    clearSession()
    return Promise.resolve(false)
  }
  refreshing ??= refreshRequest(auth.refreshToken)
    .then((tokens) => {
      saveTokens(tokens)
      return true
    })
    .catch((err) => {
      // Mất mạng hoặc backend tạm tắt (503/5xx) thì giữ phiên để thử lại sau; token không hợp lệ thì xóa phiên.
      if (!(err instanceof AuthError) || err.status === 401 || err.status === 403 || err.status === 422) clearSession()
      return false
    })
    .finally(() => {
      refreshing = null
    })
  return refreshing
}

/** fetch có gắn token; gặp 401 thì refresh 1 lần rồi gọi lại. Refresh lỗi → đăng xuất và về /dang-nhap. */
export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const withToken = (): RequestInit => {
    const headers = new Headers(init.headers)
    if (auth.accessToken) headers.set('Authorization', `Bearer ${auth.accessToken}`)
    return { ...init, headers }
  }
  const usedToken = auth.accessToken
  let res = await fetch(input, withToken())
  if (res.status === 401) {
    // Nếu request khác vừa xoay token xong trong lúc request này đang chờ, dùng token mới gọi lại ngay
    const refreshed =
      Boolean(auth.accessToken && auth.accessToken !== usedToken) || (await refresh())
    if (refreshed) res = await fetch(input, withToken())
  }
  return res
}

async function loadMe(): Promise<void> {
  try {
    const me = await meRequest(auth.accessToken)
    auth.username = me.username
    auth.role = me.role
    auth.verified = true
  } catch (err) {
    if (err instanceof AuthError && err.status === 401 && (await refresh())) return loadMe()
    if (err instanceof AuthError && err.status === 401) clearSession()
    throw err
  }
}

/** Dùng trong route guard: xác minh token đã lưu (sau F5) và lấy vai trò. Trả false nếu phải đăng nhập lại. */
export async function ensureSession(): Promise<boolean> {
  if (!isLoggedIn.value) return false
  if (auth.verified) return true
  try {
    await loadMe()
    return true
  } catch {
    return isLoggedIn.value && auth.verified
  }
}

export async function login(username: string, password: string): Promise<void> {
  saveTokens(await loginRequest(username.trim(), password))
  try {
    await loadMe()
  } catch (err) {
    clearSession()
    throw err
  }
}

export async function logout(): Promise<void> {
  const token = auth.accessToken
  clearSession()
  if (token) {
    try {
      await logoutRequest(token) // thu hồi phiên trên server; lỗi mạng vẫn coi như đã đăng xuất ở máy này
    } catch {
      /* bỏ qua */
    }
  }
}
