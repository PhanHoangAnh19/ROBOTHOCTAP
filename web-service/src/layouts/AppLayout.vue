<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Bell, BookOpen, Bot, ClipboardList, GraduationCap, Heart, LayoutDashboard, LogOut, Menu, ShieldCheck, Users, X } from 'lucide-vue-next'
import { logout, ROLE_LABEL, type Role } from '@/api/auth'
import { auth, canAccess } from '@/stores/auth'
import { ui } from '@/stores/ui'
import { announcements, refreshUnread } from '@/stores/announcements'
import { useRobotEvents } from '@/stores/robot'
import LessonDialog from '@/components/LessonDialog.vue'

const route = useRoute()
const router = useRouter()
const { state } = useRobotEvents()


const STAFF: readonly Role[] = ['admin', 'giao_vien']
const ADMIN: readonly Role[] = ['admin']
const PARENT: readonly Role[] = ['phu_huynh']
const TEACHER: readonly Role[] = ['giao_vien']

// Mục menu theo vai trò (khớp meta.roles trong router.ts): phụ huynh thấy "Con của tôi" và "Thông báo".
const nav = computed(() =>
  [
    { to: '/con-cua-toi', label: 'Con của tôi', icon: Heart, roles: PARENT },
    { to: '/', label: 'Tổng quan lớp', icon: LayoutDashboard, roles: TEACHER },
    { to: '/lop-hoc', label: auth.role === 'admin' ? 'Lớp học' : 'Lớp của tôi', icon: GraduationCap, roles: STAFF },
    { to: '/hoc-sinh', label: 'Học sinh', icon: Users, roles: STAFF },
    { to: '/bai-hoc', label: 'Nội dung bài học', icon: BookOpen, roles: STAFF },
    { to: '/bai-tap', label: 'Bài tập', icon: ClipboardList, roles: STAFF },
    { to: '/ai-chi-phi', label: 'AI & Chi phí', icon: Bot, roles: STAFF },
    { to: '/quan-tri', label: 'Quản trị', icon: ShieldCheck, roles: ADMIN },
    { to: '/thong-bao', label: 'Thông báo', icon: Bell, roles: undefined },
  ].filter((item) => canAccess(item.roles)),
)

const loggingOut = ref(false)

async function onLogout() {
  if (loggingOut.value) return
  loggingOut.value = true
  const pending = logout()
  await router.replace({ name: 'login' })
  await pending
}

function isActive(to: string) {
  return to === '/' ? route.path === '/' : route.path.startsWith(to)
}

// Đóng menu điện thoại khi chuyển trang; cập nhật số thông báo chưa đọc
watch(() => route.fullPath, () => {
  ui.sidebarOpen = false
  refreshUnread()
})

// Hỏi số thông báo chưa đọc mỗi phút (thông báo mới của cô giáo / nhà trường)
let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  refreshUnread()
  timer = setInterval(refreshUnread, 60_000)
})
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="min-h-screen lg:flex">
    <!-- Thanh trên cùng cho điện thoại -->
    <header class="sticky top-0 z-30 flex items-center justify-between bg-sidebar px-4 py-3 text-white lg:hidden">
      <span class="font-semibold">Trợ lý học tập</span>
      <button class="relative rounded-lg p-1.5 hover:bg-sidebar-hover" aria-label="Mở menu" @click="ui.sidebarOpen = true">
        <Menu class="size-5" />
        <!-- Chấm đỏ: có thông báo chưa đọc (điện thoại không thấy menu bên) -->
        <span v-if="announcements.unread" class="absolute right-0.5 top-0.5 size-2.5 rounded-full bg-rose-500 ring-2 ring-sidebar" />
      </button>
    </header>

    <!-- Lớp phủ khi mở menu trên điện thoại -->
    <div v-if="ui.sidebarOpen" class="fixed inset-0 z-40 bg-black/40 lg:hidden" @click="ui.sidebarOpen = false" />

    <aside
      :class="ui.sidebarOpen ? 'translate-x-0' : '-translate-x-full'"
      class="fixed inset-y-0 left-0 z-50 flex w-60 flex-col bg-sidebar text-slate-300 transition-transform lg:translate-x-0"
    >
      <div class="flex items-center justify-between px-5 py-5">
        <span class="text-base font-semibold text-white">Trợ lý học tập</span>
        <button class="rounded p-1 hover:bg-sidebar-hover lg:hidden" aria-label="Đóng menu" @click="ui.sidebarOpen = false">
          <X class="size-4" />
        </button>
      </div>

      <nav class="space-y-0.5 px-3">
        <RouterLink
          v-for="item in nav"
          :key="item.to"
          :to="item.to"
          :class="isActive(item.to) ? 'bg-sidebar-hover text-white' : 'hover:bg-sidebar-hover hover:text-white'"
          class="flex items-center gap-3 rounded-lg px-3 py-2 text-sm"
        >
          <component :is="item.icon" class="size-4" />
          <span class="flex-1">{{ item.label }}</span>
          <span v-if="item.to === '/thong-bao' && announcements.unread" data-part="unread"
            class="rounded-full bg-rose-500 px-1.5 text-[11px] font-semibold leading-5 text-white tabular-nums"
            :aria-label="`${announcements.unread} thông báo chưa đọc`">{{ announcements.unread > 99 ? '99+' : announcements.unread }}</span>
        </RouterLink>
      </nav>

      <!-- Trạng thái kết nối backend -->
      <div class="mt-auto border-t border-white/10 px-5 py-4 text-xs">
        <div class="flex items-center gap-2">
          <span :class="state.online ? 'bg-emerald-400' : 'bg-slate-500'" class="size-2 rounded-full" />
          <span>{{ state.online ? 'Đã kết nối backend' : 'Chưa kết nối backend' }}</span>
        </div>
      </div>

      <!-- Người đang đăng nhập + đăng xuất -->
      <div class="flex items-center gap-3 border-t border-white/10 px-5 py-4">
        <div class="grid size-8 shrink-0 place-items-center rounded-full bg-brand-600 text-sm font-semibold uppercase text-white">
          {{ auth.username.charAt(0) || '?' }}
        </div>
        <div class="min-w-0 flex-1 text-xs">
          <p class="truncate font-medium text-white">{{ auth.username }}</p>
          <p class="text-slate-500">{{ auth.role ? ROLE_LABEL[auth.role] : '' }}</p>
        </div>
        <button :disabled="loggingOut" class="rounded-lg p-1.5 hover:bg-sidebar-hover hover:text-white disabled:opacity-50" aria-label="Đăng xuất" title="Đăng xuất" @click="onLogout">
          <LogOut class="size-4" />
        </button>
      </div>
    </aside>

    <!-- Thanh bên cố định theo màn hình (fixed) nên luôn cao hết khung nhìn khi cuộn; chừa lề trái bằng bề rộng thanh bên -->
    <main class="min-w-0 flex-1 lg:ml-60">
      <slot />
    </main>

    <LessonDialog />
  </div>
</template>
