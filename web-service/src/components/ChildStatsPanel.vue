<script setup lang="ts">
// Thống kê cảnh báo 7 ngày của MỘT bé: ô số theo từng loại nhắc nhở + cột "tổng nhắc nhở mỗi ngày".
// Chỉ một chuỗi số liệu nên dùng một màu, không cần chú giải; số cụ thể hiện khi rê chuột / chạm và trong bảng ẩn cho trình đọc màn hình.
import { computed } from 'vue'
import { shortDate, type ChildStats } from '@/api/family'

const props = defineProps<{ stats: ChildStats; hasRobot: boolean }>()

const TILES = [
  { key: 'neck', label: 'Gập cổ' },
  { key: 'shoulder', label: 'Lệch vai' },
  { key: 'distance', label: 'Cúi sát bàn' },
  { key: 'attention', label: 'Mất tập trung' },
] as const

const WEEKDAY = ['CN', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7']

const days = computed(() =>
  props.stats.days.map((d) => {
    const total = d.neck + d.shoulder + d.distance + d.attention
    return { ...d, total, weekday: WEEKDAY[new Date(d.day + 'T00:00:00').getDay()] }
  }),
)
const max = computed(() => Math.max(1, ...days.value.map((d) => d.total)))
const totalWarnings = computed(() => days.value.reduce((sum, d) => sum + d.total, 0))
const worst = computed(() => {
  const t = props.stats.totals
  const top = [...TILES].sort((a, b) => t[b.key] - t[a.key])[0]
  return t[top.key] > 0 ? top.label.toLowerCase() : null
})

const tip = (d: (typeof days.value)[number]) =>
  `${d.weekday} ${shortDate(d.day)}: ${d.total} nhắc nhở (cổ ${d.neck}, vai ${d.shoulder}, cúi sát ${d.distance}, tập trung ${d.attention})`
</script>

<template>
  <div>
    <p class="text-sm text-slate-600">
      7 ngày qua robot đã nhắc con <b class="text-slate-900">{{ totalWarnings }}</b> lần<template v-if="worst">, nhiều nhất là <b class="text-slate-900">{{ worst }}</b></template>.
      Con hỏi AI <b class="text-slate-900">{{ stats.totals.ai }}</b> lần.
    </p>

    <dl class="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
      <div v-for="t in TILES" :key="t.key" :data-stat="t.key" class="rounded-xl bg-slate-50 px-3 py-2">
        <dt class="text-xs text-slate-500">{{ t.label }}</dt>
        <dd class="text-xl font-semibold tabular-nums text-slate-900">{{ stats.totals[t.key] }}</dd>
      </div>
    </dl>

    <figure class="mt-4">
      <figcaption class="text-xs font-medium text-slate-500">Tổng nhắc nhở mỗi ngày</figcaption>
      <div class="mt-2 flex h-28 items-end gap-2 border-b border-slate-200" aria-hidden="true" data-chart="daily">
        <div v-for="d in days" :key="d.day" :title="tip(d)" class="group relative flex h-full flex-1 items-end justify-center">
          <div v-if="d.total" class="w-full max-w-8 rounded-t bg-brand-500 transition-opacity group-hover:opacity-80"
            :style="{ height: `${(d.total / max) * 100}%` }" />
          <span class="pointer-events-none absolute bottom-full mb-1 hidden whitespace-nowrap rounded bg-slate-900 px-1.5 py-0.5 text-[11px] text-white group-hover:block">
            {{ d.total }}
          </span>
        </div>
      </div>
      <div class="mt-1 flex gap-2 text-center text-[11px] text-slate-500" aria-hidden="true">
        <span v-for="d in days" :key="d.day" class="flex-1">{{ d.weekday }}<br />{{ shortDate(d.day) }}</span>
      </div>
      <table class="sr-only">
        <caption>Số lần nhắc nhở theo ngày</caption>
        <thead><tr><th>Ngày</th><th>Gập cổ</th><th>Lệch vai</th><th>Cúi sát bàn</th><th>Mất tập trung</th></tr></thead>
        <tbody>
          <tr v-for="d in days" :key="d.day">
            <td>{{ shortDate(d.day) }}</td><td>{{ d.neck }}</td><td>{{ d.shoulder }}</td><td>{{ d.distance }}</td><td>{{ d.attention }}</td>
          </tr>
        </tbody>
      </table>
    </figure>
    <p v-if="!hasRobot && !totalWarnings" class="mt-2 text-xs text-slate-400">Ghép robot để bắt đầu ghi nhận thống kê của con.</p>
  </div>
</template>
