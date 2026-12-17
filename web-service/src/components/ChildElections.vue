<script setup lang="ts">
// Tab "Bầu chọn" của một bé (trang Con của tôi): phụ huynh bầu thay con cho từng chức danh,
// đổi / bỏ phiếu khi cuộc bầu chọn còn mở; khi giáo viên đã đóng thì xem kết quả.
import { onMounted, ref } from 'vue'
import { Check, Crown, Vote } from 'lucide-vue-next'
import { AdminApiError } from '@/api/admin'
import { castVote, childElections, leaders, type Election, type ElectionPosition } from '@/api/elections'
import { shortDateTime } from '@/api/family'

const props = defineProps<{ studentId: number; nickname: string; hasClass: boolean }>()

const elections = ref<Election[]>([])
const loading = ref(true)
const busy = ref(false)
const notice = ref<{ kind: 'ok' | 'error'; text: string } | null>(null)

const errorText = (err: unknown) => (err instanceof AdminApiError ? err.message : 'Có lỗi xảy ra, thử lại sau')

async function load() {
  loading.value = true
  try {
    elections.value = await childElections(props.studentId)
  } catch (err) {
    notice.value = { kind: 'error', text: errorText(err) }
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function vote(e: Election, p: ElectionPosition, candidateId: number | null, label: string) {
  busy.value = true
  notice.value = null
  try {
    const updated = await castVote(props.studentId, e.id, p.id, candidateId)
    elections.value = elections.value.map((x) => (x.id === e.id ? updated : x))
    notice.value = { kind: 'ok', text: candidateId === null ? `Đã bỏ phiếu ${p.name}` : `Đã bầu ${label} làm ${p.name}` }
  } catch (err) {
    notice.value = { kind: 'error', text: errorText(err) }
    await load()
  } finally {
    busy.value = false
  }
}

const votedCount = (e: Election) => e.positions.filter((p) => p.my_vote !== null).length
const nameOf = (e: Election, id: number | null) => e.candidates.find((c) => c.id === id)?.nickname ?? ''
</script>

<template>
  <div data-part="elections">
    <p v-if="notice" role="status" data-notice="vote"
      :class="notice.kind === 'ok' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'"
      class="mb-2 rounded-lg px-3 py-2 text-sm">{{ notice.text }}</p>

    <p v-if="loading && !elections.length" class="text-sm text-slate-400">Đang tải...</p>
    <ul v-else-if="elections.length" class="space-y-3">
      <li v-for="e in elections" :key="e.id" :data-election="e.title" :data-status="e.status" class="rounded-xl border border-slate-200 p-3">
        <div class="flex flex-wrap items-start justify-between gap-2">
          <div class="min-w-0">
            <p class="flex items-center gap-1.5 font-medium"><Vote class="size-4 text-brand-600" /> {{ e.title }}</p>
            <p class="text-xs text-slate-500">Lớp {{ e.class_name }} · mở {{ shortDateTime(e.created_at) }}</p>
          </div>
          <span :class="e.status === 'open' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'"
            class="shrink-0 rounded-md px-2 py-0.5 text-xs font-semibold" data-part="status">
            {{ e.status === 'open' ? `Đang mở · ${nickname} đã bầu ${votedCount(e)}/${e.positions.length}` : 'Đã có kết quả' }}
          </span>
        </div>

        <!-- Đang mở: chọn 1 bạn cho mỗi chức danh (bấm lại bạn đã chọn để bỏ) -->
        <template v-if="e.status === 'open'">
          <p class="mt-1 text-xs text-slate-500">Cùng con chọn bạn phù hợp cho mỗi chức danh. Phiếu kín: cô giáo chỉ thấy tổng số phiếu.</p>
          <section v-for="p in e.positions" :key="p.id" :data-position="p.name" class="mt-2">
            <h4 class="text-sm font-medium">{{ p.name }}
              <span v-if="p.my_vote !== null" class="font-normal text-emerald-700" data-part="my-vote">— đã bầu {{ nameOf(e, p.my_vote) }}</span>
            </h4>
            <div class="mt-1 flex flex-wrap gap-1.5" role="radiogroup" :aria-label="p.name">
              <button v-for="c in e.candidates" :key="c.id" role="radio" :aria-checked="p.my_vote === c.id" :disabled="busy" :data-candidate="c.nickname"
                :class="p.my_vote === c.id ? 'border-brand-600 bg-brand-600 text-white' : 'border-slate-200 bg-white hover:border-brand-400'"
                class="inline-flex items-center gap-1 rounded-full border px-3 py-1 text-sm disabled:opacity-60"
                @click="vote(e, p, p.my_vote === c.id ? null : c.id, c.nickname)">
                <Check v-if="p.my_vote === c.id" class="size-3.5" /> {{ c.nickname }}
              </button>
            </div>
          </section>
        </template>

        <!-- Đã đóng: kết quả -->
        <div v-else class="mt-2 grid gap-2 sm:grid-cols-2">
          <section v-for="p in e.positions" :key="p.id" :data-position="p.name" class="rounded-lg bg-slate-50 p-2.5 text-sm">
            <h4 class="font-medium">{{ p.name }}</h4>
            <p v-if="leaders(p).length" class="flex items-center gap-1 font-semibold text-amber-700" data-part="leader">
              <Crown class="size-4" /> {{ leaders(p).map((c) => c.nickname).join(', ') }}{{ leaders(p).length > 1 ? ' (hòa)' : '' }}
            </p>
            <p v-else class="text-slate-400">Chưa có phiếu</p>
            <p class="mt-0.5 text-xs text-slate-500">
              {{ (p.results ?? []).filter((c) => c.votes).map((c) => `${c.nickname} ${c.votes}`).join(' · ') || '—' }}
            </p>
            <p v-if="p.my_vote !== null" class="text-xs text-slate-500">{{ nickname }} đã bầu {{ nameOf(e, p.my_vote) }}</p>
          </section>
        </div>
      </li>
    </ul>
    <p v-else class="text-sm text-slate-400">
      {{ hasClass ? 'Lớp của con chưa có cuộc bầu chọn nào.' : 'Cho con vào lớp (nhập mã lớp ở trên) để tham gia bầu chọn của lớp.' }}
    </p>
  </div>
</template>
