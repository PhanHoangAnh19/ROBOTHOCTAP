<script setup lang="ts">
// Bài tập của mọi lớp: giáo viên thấy lớp mình, admin thấy tất cả (chỉ xem). Giao / xóa bài ở trang "Lớp của tôi".
import { computed, onMounted, ref } from 'vue'
import { RefreshCw } from 'lucide-vue-next'
import { AdminApiError } from '@/api/admin'
import { isOverdue, listHomework, shortDate, type Homework } from '@/api/family'
import { auth } from '@/stores/auth'

const items = ref<Homework[]>([])
const loading = ref(true)
const error = ref('')
const isAdmin = computed(() => auth.role === 'admin')

async function load() {
  loading.value = true
  error.value = ''
  try {
    items.value = await listHomework()
  } catch (err) {
    error.value = err instanceof AdminApiError ? err.message : 'Có lỗi xảy ra, thử lại sau'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-4xl p-4 sm:p-6 lg:p-8">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-2xl font-bold tracking-tight">Bài tập</h1>
        <p class="mt-1 text-sm text-slate-500">
          {{ isAdmin ? 'Bài tập giáo viên đã giao ở mọi lớp (chỉ xem).' : 'Bài tập đã giao ở các lớp của bạn.' }}
          Phụ huynh nộp bài làm của con bằng chữ; xem và nhận xét ở "Lớp của tôi".
          <RouterLink v-if="!isAdmin" to="/lop-hoc" class="text-brand-600 underline">Giao bài mới ở "Lớp của tôi"</RouterLink>
        </p>
      </div>
      <button class="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Tải lại" @click="load"><RefreshCw class="size-4" /></button>
    </div>

    <p v-if="error" role="status" class="mt-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{{ error }}</p>

    <ul class="mt-5 divide-y divide-slate-100 rounded-2xl border border-slate-200 bg-white">
      <li v-for="h in items" :key="h.id" :data-homework="h.title" class="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
        <div class="min-w-0 flex-1">
          <p class="font-medium">{{ h.title }}</p>
          <p class="text-xs text-slate-500">
            Lớp {{ h.class_name }}
            <template v-if="h.due_date"> · hạn <span :class="isOverdue(h.due_date) ? 'font-semibold text-rose-600' : ''">{{ shortDate(h.due_date) }}</span></template>
          </p>
        </div>
        <span
          :class="h.student_count && h.submissions.length >= h.student_count ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'"
          class="rounded-md px-2 py-0.5 text-xs font-semibold tabular-nums"
        >
          {{ h.submissions.length }}/{{ h.student_count }} bé đã nộp
          <template v-if="h.submissions.length"> · {{ h.submissions.filter((x) => x.feedback).length }} đã nhận xét</template>
        </span>
      </li>
      <li v-if="!items.length" class="px-5 py-10 text-center text-sm text-slate-400">{{ loading ? 'Đang tải...' : 'Chưa giao bài tập nào.' }}</li>
    </ul>
  </div>
</template>
