<script setup lang="ts">
// Tổng quan lớp (chỉ giáo viên): số liệu thật 7 ngày từ robot của các bé trong lớp, bài tập đã nộp, câu hay hỏi.
import { computed, onMounted, ref, watch } from 'vue'
import { Bell, Bot, ChartColumn, CheckCircle2, Download, Heart, Plus, Search, Sparkles } from 'lucide-vue-next'
import { AdminApiError } from '@/api/admin'
import {
  WARNING_THRESHOLD, classOverview, listClasses, needsAttention, shortDate as isoShort, warningCount,
  type ClassOverview, type SchoolClass,
} from '@/api/family'
import { useLessons } from '@/stores/robot'
import { openLessonDialog } from '@/stores/ui'
import { dayLabel } from '@/utils/stats'
import StatCard from '@/components/StatCard.vue'
import StudentTable from '@/components/StudentTable.vue'
import LessonDropzone from '@/components/LessonDropzone.vue'
import StudyBarChart from '@/components/charts/StudyBarChart.vue'
import ReminderLineChart from '@/components/charts/ReminderLineChart.vue'

const { lessons } = useLessons()

const classes = ref<SchoolClass[]>([])
const classId = ref<number | null>(null) // null = tất cả lớp của tôi
const data = ref<ClassOverview>({ students: [], daily: [], top_questions: [] })
const loading = ref(true)
const error = ref('')
const search = ref('')

async function load() {
  loading.value = true
  error.value = ''
  try {
    data.value = await classOverview(classId.value)
  } catch (err) {
    error.value = err instanceof AdminApiError ? err.message : 'Có lỗi xảy ra, thử lại sau'
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  try {
    classes.value = await listClasses()
  } catch {
    /* lỗi hiện ở load() */
  }
  await load()
})
watch(classId, load)

const title = computed(() => {
  const c = classes.value.find((x) => x.id === classId.value)
  return c ? `Lớp ${c.name}` : 'Tất cả lớp của tôi'
})
const rangeLabel = computed(() => {
  const d = data.value.daily
  return d.length ? `${isoShort(d[0].day)} — ${isoShort(d[d.length - 1].day)}` : ''
})

const students = computed(() =>
  data.value.students.filter((s) => s.nickname.toLowerCase().includes(search.value.trim().toLowerCase())),
)

// ── 4 thẻ thống kê (cả lớp đang xem, không lọc theo ô tìm kiếm) ──────────────
const all = computed(() => data.value.students)
const withRobot = computed(() => all.value.filter((s) => s.robot).length)
const posture = computed(() => all.value.reduce((a, s) => a + s.neck + s.shoulder + s.distance, 0))
const attentionWarnings = computed(() => all.value.reduce((a, s) => a + s.attention, 0))
const homeworkTotal = computed(() => all.value.reduce((a, s) => a + s.homework_total, 0))
const homeworkSubmitted = computed(() => all.value.reduce((a, s) => a + s.homework_submitted, 0))
const homeworkMissing = computed(() => all.value.filter((s) => s.homework_submitted < s.homework_total).length)
const attention = computed(() => all.value.filter(needsAttention))
const manyWarnings = computed(() => all.value.filter((s) => warningCount(s) >= WARNING_THRESHOLD).length)

// ── Biểu đồ 7 ngày ───────────────────────────────────────────────────────────
const chartLabels = computed(() => data.value.daily.map((d) => dayLabel(new Date(d.day + 'T00:00:00'))))

const todayLessons = computed(() => lessons.filter((l) => l.date === new Date().toISOString().slice(0, 10)))

// ── Xuất báo cáo CSV (số liệu thật) ──────────────────────────────────────────
function exportReport() {
  const header = ['Học sinh', 'Khối', 'Lớp', 'Robot', 'Gập cổ', 'Lệch vai', 'Cúi sát bàn', 'Mất tập trung', 'Hỏi AI', 'Phút học', 'Bài đã nộp']
  const rows = all.value.map((s) => [
    s.nickname, s.grade, s.classes.map((c) => c.name).join(' / '), s.robot ? s.robot.name : 'Chưa ghép',
    s.neck, s.shoulder, s.distance, s.attention, s.ai, s.study_minutes, `${s.homework_submitted}/${s.homework_total}`,
  ])
  const csv = [header, ...rows].map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(',')).join('\n')
  const url = URL.createObjectURL(new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' }))
  const a = Object.assign(document.createElement('a'), { href: url, download: `bao-cao-lop-${new Date().toISOString().slice(0, 10)}.csv` })
  a.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div class="mx-auto max-w-7xl p-4 sm:p-6 lg:p-8">
    <!-- Tiêu đề + hành động -->
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-bold tracking-tight">{{ title }}</h1>
        <p class="mt-1 text-sm text-slate-500">{{ all.length }} học sinh<template v-if="rangeLabel"> · 7 ngày {{ rangeLabel }}</template></p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <label class="relative">
          <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
          <input
            v-model="search"
            placeholder="Tìm học sinh..."
            class="w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm outline-none focus:border-brand-500 sm:w-56"
          />
        </label>
        <button :disabled="!all.length" class="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium hover:bg-slate-50 disabled:opacity-50" @click="exportReport">
          <Download class="size-4" /> Xuất báo cáo
        </button>
        <button
          class="inline-flex items-center gap-2 rounded-lg bg-gradient-to-r from-brand-500 to-brand-700 px-3 py-2 text-sm font-semibold text-white hover:opacity-90"
          @click="openLessonDialog()"
        >
          <Plus class="size-4" /> Nạp bài học
        </button>
      </div>
    </div>

    <!-- Lọc theo lớp thật của giáo viên -->
    <div class="mt-5 flex flex-wrap gap-2" data-class-filter>
      <button
        v-for="c in [{ id: null, name: 'Tất cả lớp' }, ...classes]"
        :key="String(c.id)"
        :class="classId === c.id ? 'bg-brand-600 text-white' : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-50'"
        class="rounded-full px-3.5 py-1.5 text-sm font-medium"
        @click="classId = c.id"
      >
        {{ c.id === null ? c.name : `Lớp ${c.name}` }}
      </button>
    </div>

    <p v-if="error" role="status" class="mt-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{{ error }}</p>
    <div v-if="!loading && !classes.length" class="mt-5 rounded-2xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500" data-empty-overview>
      Bạn chưa có lớp nào. Vào <RouterLink to="/lop-hoc" class="text-brand-600 underline">Lớp của tôi</RouterLink> để tạo lớp
      và gửi mã lớp cho phụ huynh — số liệu sẽ hiện ở đây khi robot của các bé gửi về.
    </div>

    <!-- 4 thẻ thống kê -->
    <div class="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <StatCard
        :icon="Bot"
        icon-class="bg-violet-50 text-violet-500"
        label="Học sinh có robot"
        :value="`${withRobot}/${all.length} em`"
        :sub="all.length - withRobot ? `${all.length - withRobot} em chưa ghép robot` : all.length ? 'Tất cả đã ghép robot' : 'Chưa có học sinh'"
      />
      <StatCard
        :icon="Bell"
        icon-class="bg-rose-50 text-rose-500"
        label="Robot nhắc nhở (7 ngày)"
        :value="`${posture + attentionWarnings} lần`"
        :sub="`${posture} tư thế · ${attentionWarnings} mất tập trung`"
      />
      <StatCard
        :icon="CheckCircle2"
        icon-class="bg-emerald-50 text-emerald-600"
        label="Bài tập đã nộp"
        :value="homeworkTotal ? `${homeworkSubmitted}/${homeworkTotal} bài` : '—'"
        :sub="!homeworkTotal ? 'Chưa giao bài tập' : homeworkMissing ? `${homeworkMissing} em còn bài chưa nộp` : 'Đã nộp đủ'"
        :sub-class="homeworkMissing ? 'text-rose-500 font-medium' : 'text-emerald-600'"
      />
      <StatCard
        :icon="Heart"
        icon-class="bg-amber-50 text-amber-600"
        label="Cần quan tâm"
        :value="`${attention.length} em`"
        :sub="`${manyWarnings} em ≥ ${WARNING_THRESHOLD} lần nhắc · ${homeworkMissing} em thiếu bài`"
      />
    </div>

    <div class="mt-5 grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
      <div class="min-w-0 space-y-5">
        <StudentTable :students="students" :loading="loading"
          :empty-text="all.length ? 'Không tìm thấy học sinh phù hợp.' : 'Chưa có bé nào vào lớp. Gửi mã lớp cho phụ huynh.'" />

        <section class="rounded-2xl border border-slate-200 bg-white p-5">
          <h2 class="flex items-center gap-2 font-semibold"><ChartColumn class="size-4.5 text-brand-600" /> Thống kê 7 ngày</h2>
          <div class="mt-4 grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div>
              <p class="mb-2 text-sm text-slate-500">Thời lượng học (phút, theo hoạt động robot ghi nhận)</p>
              <StudyBarChart :labels="chartLabels" :minutes="data.daily.map((d) => d.study_minutes)" />
            </div>
            <div>
              <p class="mb-2 text-sm text-slate-500">Tần suất robot nhắc nhở (lần)</p>
              <ReminderLineChart :labels="chartLabels" :posture="data.daily.map((d) => d.posture)" :attention="data.daily.map((d) => d.attention)" />
            </div>
          </div>
        </section>
      </div>

      <!-- Cột phải -->
      <aside class="space-y-5">
        <section class="rounded-2xl border border-slate-200 bg-white p-5">
          <div class="flex items-center justify-between">
            <h2 class="font-semibold">Nạp bài học hôm nay</h2>
            <span class="rounded-full bg-brand-50 px-2.5 py-0.5 text-xs font-medium text-brand-700">Tất cả học sinh</span>
          </div>
          <LessonDropzone class="mt-4" />
          <div
            v-for="l in todayLessons.slice(0, 3)"
            :key="l.id"
            class="mt-3 flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800"
          >
            <CheckCircle2 class="size-4 shrink-0" />
            <span class="min-w-0 flex-1 truncate">{{ l.subject }} · {{ l.summary }}</span>
          </div>
        </section>

        <section class="rounded-2xl border border-slate-200 bg-white p-5" data-top-questions>
          <div class="flex items-center justify-between">
            <h2 class="flex items-center gap-2 font-semibold"><Sparkles class="size-4 text-brand-600" /> Cả lớp hay hỏi robot</h2>
            <span class="text-xs text-slate-400">7 ngày</span>
          </div>
          <ul v-if="data.top_questions.length" class="mt-3 space-y-3">
            <li v-for="q in data.top_questions" :key="q.text">
              <div class="flex items-start justify-between gap-3 text-sm">
                <span class="text-slate-700">“{{ q.text }}”</span>
                <span class="shrink-0 font-medium text-brand-600">{{ q.count }} em</span>
              </div>
              <div class="mt-1.5 h-1.5 rounded-full bg-brand-100">
                <div class="h-full rounded-full bg-brand-500" :style="{ width: `${(q.count / data.top_questions[0].count) * 100}%` }" />
              </div>
            </li>
          </ul>
          <p v-else class="mt-3 text-sm text-slate-400">Chưa có câu hỏi nào từ robot của các bé trong 7 ngày qua.</p>
        </section>
      </aside>
    </div>
  </div>
</template>
