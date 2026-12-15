// Trạng thái đăng nhập dùng chung (#15). Token lưu trong sessionStorage: F5 vẫn còn đăng nhập,
// đóng tab là phải đăng nhập lại. Không lưu mật khẩu, không in token ra console.
import { computed, reactive } from 'vue'
import { AuthError, loginRequest, logoutRequest, meRequest, refreshRequest, registerRequest, type Role, type Tokens } from '@/api/auth'

const STORAGE_KEY = 'rht_auth'

interface Saved {
  accessToken: string
  refreshToken: string
}

function load(): Saved | null {
  try {
    const raw = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || 'null')
    return raw?.accessToken && raw?.refreshToken ? raw : null
  } catch {
    return null
  }
}

const saved = load()

export const auth = reactive({
  accessToken: saved?.accessToken ?? '',
  refreshToken: saved?.refreshToken ?? '',
  username: '',
  role: null as Role | null,
  /** Đã hỏi /auth/me xong cho token hiện tại chưa */
  verified: false,
})

export const isLoggedIn = computed(() => Boolean(auth.accessToken && auth.refreshToken))

function saveTokens(tokens: Tokens) {
  auth.accessToken = tokens.access_token
  auth.refreshToken = tokens.refresh_token
  sessionStorage.setItem(STORAGE_KEY, JSON.stringify({ accessToken: auth.accessToken, refreshToken: auth.refreshToken }))
}

export function clearSession() {
  auth.accessToken = ''
  auth.refreshToken = ''
  auth.username = ''
  auth.role = null
  auth.verified = false
  sessionStorage.removeItem(STORAGE_KEY)
}

// Refresh token chỉ dùng được 1 lần: nhiều request cùng gặp 401 phải chờ CHUNG một lần refresh,
// nếu không request thứ hai dùng lại token cũ sẽ bị 401 và người dùng bị đăng xuất oan.
let refreshing: Promise<boolean> | null = null

export function refreshTokens(): Promise<boolean> {
  if (!auth.refreshToken) return Promise.resolve(false)
  refreshing ??= refreshRequest(auth.refreshToken)
    .then((tokens) => {
      saveTokens(tokens)
      return true
    })
    .catch((err) => {
      // Mất mạng thì giữ phiên để thử lại sau; token không hợp lệ thì đăng xuất.
      if (!(err instanceof AuthError) || err.status === 401) clearSession()
      return false
    })
    .finally(() => {
      refreshing = null
    })
  return refreshing
}

/** fetch có gắn token; gặp 401 thì refresh 1 lần rồi gọi lại. Refresh lỗi → phiên đã bị xóa. */
export async function apiFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const withToken = (): RequestInit => ({
    ...init,
    headers: { ...(init.headers as Record<string, string>), Authorization: `Bearer ${auth.accessToken}` },
  })
  let res = await fetch(input, withToken())
  if (res.status === 401 && (await refreshTokens())) res = await fetch(input, withToken())
  return res
}

async function loadMe(): Promise<void> {
  try {
    const me = await meRequest(auth.accessToken)
    auth.username = me.username
    auth.role = me.role
    auth.verified = true
  } catch (err) {
    if (err instanceof AuthError && err.status === 401 && (await refreshTokens())) return loadMe()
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
  await startSession(() => loginRequest(username.trim(), password))
}

/** Tự tạo tài khoản rồi vào luôn (không phải đăng nhập lại). Có mã mời -> giáo viên, không có -> phụ huynh. */
export async function register(username: string, password: string, inviteCode?: string): Promise<void> {
  await startSession(() => registerRequest(username.trim(), password, inviteCode))
}

async function startSession(request: () => Promise<Tokens>): Promise<void> {
  saveTokens(await request())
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

/** Vai trò hiện tại có được thấy mục này không (không khai báo roles = ai cũng thấy). */
export function canAccess(roles?: readonly Role[]): boolean {
  return !roles || (auth.role !== null && roles.includes(auth.role))
}
