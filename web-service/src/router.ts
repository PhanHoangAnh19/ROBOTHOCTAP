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

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/dang-nhap', name: 'login', component: () => import('@/views/LoginView.vue'), meta: { public: true } },
    { path: '/', name: 'overview', component: () => import('@/views/OverviewView.vue') },
    { path: '/hoc-sinh', name: 'students', component: () => import('@/views/StudentsView.vue') },
    { path: '/hoc-sinh/:id', name: 'student', component: () => import('@/views/StudentDetailView.vue'), props: true },
    { path: '/bai-hoc', name: 'lessons', component: () => import('@/views/LessonsView.vue'), meta: { roles: STAFF } },
    { path: '/bai-tap', name: 'homework', component: () => import('@/views/HomeworkView.vue'), meta: { roles: STAFF } },
    { path: '/ai-chi-phi', name: 'ai-cost', component: () => import('@/views/AiLogView.vue'), meta: { roles: STAFF } },
    { path: '/quan-tri', name: 'admin', component: () => import('@/views/AdminView.vue'), meta: { roles: ['admin'] } },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach(async (to) => {
  const loggedIn = await ensureSession()
  if (to.meta.public) return loggedIn ? '/' : true
  if (!loggedIn) return { name: 'login', query: to.fullPath === '/' ? {} : { redirect: to.fullPath } }
  if (!canAccess(to.meta.roles)) return '/'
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
