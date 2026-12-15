<script setup lang="ts">
// Danh sách học sinh thật: giáo viên thấy bé trong các lớp của mình, admin thấy tất cả (chỉ xem).
import { computed, onMounted, ref } from 'vue'
import { Search } from 'lucide-vue-next'
import { AdminApiError } from '@/api/admin'
import { classOverview, type OverviewStudent } from '@/api/family'
import StudentTable from '@/components/StudentTable.vue'

const all = ref<OverviewStudent[]>([])
const loading = ref(true)
const error = ref('')
const search = ref('')
const students = computed(() => all.value.filter((s) => s.nickname.toLowerCase().includes(search.value.trim().toLowerCase())))

onMounted(async () => {
  try {
    all.value = (await classOverview()).students
  } catch (err) {
    error.value = err instanceof AdminApiError ? err.message : 'Có lỗi xảy ra, thử lại sau'
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div class="mx-auto max-w-5xl p-4 sm:p-6 lg:p-8">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-2xl font-bold tracking-tight">Học sinh</h1>
        <p class="mt-1 text-sm text-slate-500">Các bé đã vào lớp của bạn. Bấm “Xem” để mở thống kê và các phiên học của từng em.</p>
      </div>
      <label class="relative">
        <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
        <input v-model="search" placeholder="Tìm học sinh..." class="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm outline-none focus:border-brand-500 sm:w-56" />
      </label>
    </div>
    <p v-if="error" role="status" class="mt-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{{ error }}</p>
    <StudentTable class="mt-5" :students="students" :loading="loading"
      :empty-text="all.length ? 'Không tìm thấy học sinh phù hợp.' : 'Chưa có bé nào vào lớp. Gửi mã lớp (trang Lớp của tôi) cho phụ huynh.'" />
  </div>
</template>
