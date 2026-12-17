<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Eye, EyeOff, LogIn } from 'lucide-vue-next'
import { AuthError } from '@/api/auth'
import { login } from '@/stores/auth'

const route = useRoute()
const router = useRouter()

const username = ref('')
const password = ref('')
const showPassword = ref(false)
const loading = ref(false)
const error = ref('')
const passwordInput = ref<HTMLInputElement | null>(null)

function safeRedirect(): string {
  const target = route.query.redirect
  // Chỉ quay về trang nội bộ (bắt đầu bằng "/" nhưng không phải "//"), tránh chuyển hướng ra ngoài.
  return typeof target === 'string' && target.startsWith('/') && !target.startsWith('//') ? target : '/'
}

async function submit() {
  if (loading.value) return
  error.value = ''
  if (!username.value.trim() || !password.value) {
    error.value = 'Vui lòng nhập đủ tên đăng nhập và mật khẩu'
    return
  }
  loading.value = true
  try {
    await login(username.value, password.value)
    password.value = ''
    await router.replace(safeRedirect())
  } catch (err) {
    error.value = err instanceof AuthError ? err.message : 'Không kết nối được máy chủ. Kiểm tra backend đã bật chưa.'
  } finally {
    loading.value = false
  }
  if (error.value) {
    // Ô nhập bị khóa trong lúc gửi nên mất con trỏ — đưa về ô mật khẩu để gõ lại và Enter ngay
    await nextTick()
    passwordInput.value?.focus() // Firefox: select() không tự chuyển con trỏ vào ô, phải focus() trước
    passwordInput.value?.select()
  }
}
</script>

<template>
  <div class="grid min-h-screen place-items-center bg-slate-50 px-4">
    <form class="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8" @submit.prevent="submit">
      <div class="mb-6 text-center">
        <div class="mx-auto mb-3 grid size-12 place-items-center rounded-xl bg-gradient-to-br from-brand-500 to-brand-700 text-white">
          <LogIn class="size-6" />
        </div>
        <h1 class="text-xl font-bold tracking-tight">Trợ lý học tập</h1>
        <p class="mt-1 text-sm text-slate-500">Đăng nhập để xem dashboard</p>
      </div>

      <label class="block text-sm">
        <span class="font-medium text-slate-700">Tên đăng nhập</span>
        <input
          v-model="username"
          autocomplete="username"
          autofocus
          :disabled="loading"
          class="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 outline-none focus:border-brand-500 disabled:bg-slate-50"
        />
      </label>

      <label class="mt-4 block text-sm">
        <span class="font-medium text-slate-700">Mật khẩu</span>
        <span class="relative mt-1 block">
          <input
            ref="passwordInput"
            v-model="password"
            :type="showPassword ? 'text' : 'password'"
            autocomplete="current-password"
            :disabled="loading"
            class="w-full rounded-lg border border-slate-200 py-2 pl-3 pr-10 outline-none focus:border-brand-500 disabled:bg-slate-50"
          />
          <button
            type="button"
            class="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-slate-700"
            :aria-label="showPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'"
            @click="showPassword = !showPassword"
          >
            <EyeOff v-if="showPassword" class="size-4" />
            <Eye v-else class="size-4" />
          </button>
        </span>
      </label>

      <p v-if="error" role="alert" class="mt-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{{ error }}</p>

      <button
        type="submit"
        :disabled="loading"
        class="mt-6 w-full rounded-lg bg-gradient-to-r from-brand-500 to-brand-700 py-2.5 text-sm font-semibold text-white hover:opacity-90 disabled:cursor-wait disabled:opacity-60"
      >
        {{ loading ? 'Đang đăng nhập...' : 'Đăng nhập' }}
      </button>

      <!-- Phụ huynh mới (vd vừa quét mã QR trên robot) tự tạo tài khoản; giữ nguyên trang cần quay lại -->
      <p class="mt-4 text-center text-sm text-slate-500">
        Phụ huynh chưa có tài khoản?
        <RouterLink :to="{ path: '/dang-ky', query: route.query }" class="font-medium text-brand-600 underline">Tạo tài khoản</RouterLink>
      </p>
      <p class="mt-1 text-center text-xs text-slate-400">Giáo viên: mở link mời nhà trường gửi để tạo tài khoản.</p>
    </form>
  </div>
</template>
