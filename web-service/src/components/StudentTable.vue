<script setup lang="ts">
// Bảng học sinh (số liệu thật 7 ngày): robot, số lần nhắc tư thế / tập trung, hỏi AI, bài tập đã nộp.
import { computed, ref } from 'vue'
import { AlertTriangle, ChevronRight, Users } from 'lucide-vue-next'
import { needsAttention, warningCount, type OverviewStudent } from '@/api/family'
import StudentAvatar from './StudentAvatar.vue'

const props = defineProps<{ students: OverviewStudent[]; loading?: boolean; emptyText?: string }>()

const sortBy = ref<'attention' | 'name'>('attention')

const sorted = computed(() =>
  [...props.students].sort((a, b) =>
    sortBy.value === 'name'
      ? a.nickname.localeCompare(b.nickname, 'vi')
      : Number(needsAttention(b)) - Number(needsAttention(a)) || warningCount(b) - warningCount(a),
  ),
)
</script>

<template>
  <section class="rounded-2xl border border-slate-200 bg-white">
    <div class="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
      <h2 class="flex items-center gap-2 font-semibold"><Users class="size-4.5 text-slate-500" /> Học sinh</h2>
      <div class="flex rounded-lg border border-slate-200 p-0.5 text-sm">
        <button
          :class="sortBy === 'attention' ? 'bg-slate-900 text-white' : 'text-slate-600'"
          class="inline-flex items-center gap-1.5 rounded-md px-3 py-1"
          @click="sortBy = 'attention'"
        >
          <AlertTriangle class="size-3.5" /> Cần chú ý trước
        </button>
        <button :class="sortBy === 'name' ? 'bg-slate-900 text-white' : 'text-slate-600'" class="rounded-md px-3 py-1" @click="sortBy = 'name'">
          Tên A–Z
        </button>
      </div>
    </div>

    <div class="overflow-x-auto">
      <table class="w-full min-w-[680px] text-left">
        <thead>
          <tr class="border-y border-slate-100 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <th class="px-5 py-2.5">Học sinh</th>
            <th class="px-3 py-2.5 text-right">Nhắc tư thế</th>
            <th class="px-3 py-2.5 text-right">Mất tập trung</th>
            <th class="px-3 py-2.5 text-right">Hỏi AI</th>
            <th class="px-3 py-2.5">Bài tập</th>
            <th class="px-5 py-2.5" />
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in sorted" :key="s.id" :data-student-row="s.nickname" class="border-b border-slate-100 last:border-0 hover:bg-slate-50/60">
            <td class="px-5 py-3">
              <div class="flex items-center gap-3">
                <StudentAvatar :name="s.nickname" />
                <div>
                  <p class="flex items-center gap-1.5 font-medium">
                    {{ s.nickname }}
                    <AlertTriangle v-if="needsAttention(s)" class="size-3.5 text-rose-500" aria-label="Cần chú ý" />
                  </p>
                  <p class="text-xs text-slate-400">
                    Lớp {{ s.grade }}{{ s.classes.length ? ' · ' + s.classes.map((c) => c.name).join(', ') : '' }} ·
                    {{ s.robot ? 'có robot' : 'chưa ghép robot' }}
                  </p>
                </div>
              </div>
            </td>
            <td class="px-3 py-3 text-right text-sm tabular-nums">{{ s.neck + s.shoulder + s.distance }}</td>
            <td class="px-3 py-3 text-right text-sm tabular-nums">{{ s.attention }}</td>
            <td class="px-3 py-3 text-right text-sm tabular-nums">{{ s.ai }}</td>
            <td class="px-3 py-3 text-sm">
              <span
                v-if="s.homework_total"
                :class="s.homework_submitted < s.homework_total ? 'bg-rose-50 text-rose-600' : 'bg-emerald-50 text-emerald-700'"
                class="rounded-md px-2 py-0.5 text-xs font-semibold tabular-nums"
              >
                {{ s.homework_submitted }}/{{ s.homework_total }} đã nộp
              </span>
              <span v-else class="text-slate-300">—</span>
            </td>
            <td class="px-5 py-3 text-right">
              <RouterLink :to="`/hoc-sinh/${s.id}`" class="inline-flex items-center gap-0.5 text-sm font-medium text-slate-600 hover:text-brand-600">
                Xem <ChevronRight class="size-4" />
              </RouterLink>
            </td>
          </tr>
          <tr v-if="!sorted.length">
            <td colspan="6" class="px-5 py-10 text-center text-sm text-slate-400">
              {{ loading ? 'Đang tải...' : emptyText || 'Chưa có học sinh nào.' }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p class="border-t border-slate-100 px-5 py-2 text-xs text-slate-400">Số liệu 7 ngày gần nhất. Biểu tượng cảnh báo: từ 10 lần nhắc hoặc còn bài chưa nộp.</p>
  </section>
</template>
