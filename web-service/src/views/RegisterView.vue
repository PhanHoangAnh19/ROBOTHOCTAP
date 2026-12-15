<script setup lang="ts">
// Phụ huynh tự tạo tài khoản (vai trò luôn là phụ huynh). Chỉ hỏi tên đăng nhập + mật khẩu:
// không thu tên thật, số điện thoại hay ảnh. Đăng ký xong vào luôn, quay lại trang đang mở (vd /ghep-robot từ mã QR).
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Eye, EyeOff, UserPlus } from 'lucide-vue-next'
import { AuthError } from '@/api/auth'
import { registerParent } from '@/stores/auth'

const route = useRoute()
const router = useRouter()

const username = ref('')
const password = ref('')
const confirm = ref('')
const showPassword = ref(false)
const loading = ref(false)
const error = ref('')

const USERNAME_RE = /^[A-Za-z0-9_.-]{3,40}$/

const problem = computed(() => {
  if (username.value && !USERNAME_RE.test(username.value.trim()))
    return 'Tên đăng nhập 3–40 ký tự, chỉ gồm chữ không dấu, số và . _ -'
  if (password.value && password.value.length < 8) return 'Mật khẩu cần ít nhất 8 ký tự'
  if (confirm.value && confirm.value !== password.value) return 'Hai mật khẩu chưa khớp'
  return ''
})
const ready = computed(() => !problem.value && username.value.trim() && password.value && confirm.value)

function safeRedirect(): string {
  const target = route.query.redirect
  return typeof target === 'string' && target.startsWith('/') && !target.startsWith('//') ? target : '/con-cua-toi'
}

async function submit() {
  if (loading.value || !ready.value) return
  error.value = ''
  loading.value = true
  try {
    await registerParent(username.value, password.value)
    await router.replace(safeRedirect())
  } catch (err) {
    error.value = err instanceof AuthError ? err.message : 'Không kết nối được máy chủ. Kiểm tra backend đã bật chưa.'
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="grid min-h-screen place-items-center bg-slate-50 px-4 py-8">
    <form class="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8" @submit.prevent="submit">
      <div class="mb-6 text-center">
        <div class="mx-auto mb-3 grid size-12 place-items-center rounded-xl bg-gradient-to-br from-brand-500 to-brand-700 text-white">
          <UserPlus class="size-6" />
        </div>
        <h1 class="text-xl font-bold tracking-tight">Tạo tài khoản phụ huynh</h1>
        <p class="mt-1 text-sm text-slate-500">Để xem thống kê học tập của con và nhận thông báo của cô giáo</p>
      </div>

      <label class="block text-sm">
        <span class="font-medium text-slate-700">Tên đăng nhập</span>
        <input v-model="username" autocomplete="username" autocapitalize="none" :disabled="loading" placeholder="vd: me_bin"
          class="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 outline-none focus:border-brand-500 disabled:bg-slate-50" />
      </label>

      <label class="mt-4 block text-sm">
        <span class="font-medium text-slate-700">Mật khẩu (ít nhất 8 ký tự)</span>
        <span class="relative mt-1 block">
          <input v-model="password" :type="showPassword ? 'text' : 'password'" autocomplete="new-password" :disabled="loading"
            class="w-full rounded-lg border border-slate-200 py-2 pl-3 pr-10 outline-none focus:border-brand-500 disabled:bg-slate-50" />
          <button type="button" class="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-slate-700"
            :aria-label="showPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'" @click="showPassword = !showPassword">
            <EyeOff v-if="showPassword" class="size-4" />
            <Eye v-else class="size-4" />
          </button>
        </span>
      </label>

      <label class="mt-4 block text-sm">
        <span class="font-medium text-slate-700">Nhập lại mật khẩu</span>
        <input v-model="confirm" :type="showPassword ? 'text' : 'password'" autocomplete="new-password" :disabled="loading" data-field="confirm"
          class="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 outline-none focus:border-brand-500 disabled:bg-slate-50" />
      </label>

      <p v-if="problem || error" role="alert" class="mt-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{{ error || problem }}</p>

      <button type="submit" :disabled="loading || !ready"
        class="mt-6 w-full rounded-lg bg-gradient-to-r from-brand-500 to-brand-700 py-2.5 text-sm font-semibold text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-60">
        {{ loading ? 'Đang tạo tài khoản...' : 'Tạo tài khoản' }}
      </button>

      <p class="mt-4 text-center text-sm text-slate-500">
        Đã có tài khoản?
        <RouterLink :to="{ path: '/dang-nhap', query: route.query }" class="font-medium text-brand-600 underline">Đăng nhập</RouterLink>
      </p>
    </form>
  </div>
</template>
