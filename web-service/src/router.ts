import { watch } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import type { Role } from '@/api/auth'
import { auth, canAccess, ensureSession } from '@/stores/auth'

declare module 'vue-router' {
  interface RouteMeta {
    /** Trang không cần đăng nhập (chỉ trang đăng nhập) */
    public?: boolean
    /** Vai trò được vào; không khai báo = mọi tài khoản đã đăng nhập */
    roles?: readonly Role[]
  }
}

const STAFF: readonly Role[] = ['admin', 'giao_vien']

const TEACHER: readonly Role[] = ['giao_vien']

/** Trang chủ theo vai trò: giáo viên "Tổng quan lớp", phụ huynh "Con của tôi", admin "Quản trị". */
export function homeFor(role: Role | null): string {
  if (role === 'phu_huynh') return '/con-cua-toi'
  if (role === 'admin') return '/quan-tri'
  return '/'
}

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/dang-nhap', name: 'login', component: () => import('@/views/LoginView.vue'), meta: { public: true } },
    { path: '/dang-ky', name: 'register', component: () => import('@/views/RegisterView.vue'), meta: { public: true } },
    // Mở từ mã QR trên robot: /ghep-robot?ma=<mã ghép>
    { path: '/ghep-robot', name: 'pair-robot', component: () => import('@/views/PairRobotView.vue'), meta: { roles: ['phu_huynh'] } },
    { path: '/', name: 'overview', component: () => import('@/views/OverviewView.vue'), meta: { roles: TEACHER } },
    { path: '/hoc-sinh', name: 'students', component: () => import('@/views/StudentsView.vue'), meta: { roles: STAFF } },
    { path: '/hoc-sinh/:id', name: 'student', component: () => import('@/views/StudentDetailView.vue'), props: true, meta: { roles: STAFF } },
    { path: '/con-cua-toi', name: 'children', component: () => import('@/views/ChildrenView.vue'), meta: { roles: ['phu_huynh'] } },
    { path: '/lop-hoc', name: 'classes', component: () => import('@/views/ClassesView.vue'), meta: { roles: STAFF } },
    { path: '/bai-hoc', name: 'lessons', component: () => import('@/views/LessonsView.vue'), meta: { roles: STAFF } },
    { path: '/bai-tap', name: 'homework', component: () => import('@/views/HomeworkView.vue'), meta: { roles: STAFF } },
    { path: '/ai-chi-phi', name: 'ai-cost', component: () => import('@/views/AiLogView.vue'), meta: { roles: STAFF } },
    { path: '/thong-bao', name: 'announcements', component: () => import('@/views/AnnouncementsView.vue') },
    { path: '/quan-tri', name: 'admin', component: () => import('@/views/AdminView.vue'), meta: { roles: ['admin'] } },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach(async (to) => {
  const loggedIn = await ensureSession()
  if (to.meta.public) return loggedIn ? homeFor(auth.role) : true
  if (!loggedIn) return { name: 'login', query: to.fullPath === '/' ? {} : { redirect: to.fullPath } }
  // Sai vai trò → về trang chủ của vai trò đó (không về '/' cố định, tránh vòng lặp chuyển hướng với phụ huynh)
  if (!canAccess(to.meta.roles)) return homeFor(auth.role)
  return true
})

// Phiên bị xóa giữa chừng (đăng xuất, refresh token hết hạn) → quay về trang đăng nhập.
watch(
  () => auth.accessToken,
  (token, previous) => {
    const current = router.currentRoute.value
    if (previous && !token && !current.meta.public) {
      router.replace({ name: 'login', query: { redirect: current.fullPath } })
    }
  },
)

export default router
