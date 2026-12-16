// Trạng thái đăng nhập dùng chung (#15). Token lưu trong sessionStorage: F5 vẫn còn đăng nhập,
// đóng tab là phải đăng nhập lại. Không lưu mật khẩu, không in token ra console.
import { computed, reactive } from 'vue'
import type { Role, Tokens } from '@/api/auth'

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

export function saveTokens(tokens: Tokens) {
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

/** Vai trò hiện tại có được thấy mục này không (không khai báo roles = ai cũng thấy). */
export function canAccess(roles?: readonly Role[]): boolean {
  return !roles || (auth.role !== null && roles.includes(auth.role))
}
