<script setup lang="ts">
// Bầu chọn ban cán sự cho một lớp (trang Lớp học).
// Giáo viên của lớp: tạo cuộc bầu chọn, thêm / xóa chức danh tùy ý (cả khi đang mở), đóng / mở lại, xóa.
// Admin: chỉ xem. Phiếu kín: chỉ hiện số phiếu từng bạn, không hiện ai bầu ai.
import { reactive, ref, watch } from 'vue'
import { Crown, Lock, LockOpen, Plus, Trash2, Vote, X } from 'lucide-vue-next'
import { AdminApiError } from '@/api/admin'
import {
  addPosition, classElections, createElection, DEFAULT_POSITIONS, deleteElection, deletePosition, leaders, setElectionOpen,
  type Election, type ElectionPosition,
} from '@/api/elections'
import { shortDateTime } from '@/api/family'

const props = defineProps<{ classId: number; className: string; readOnly: boolean }>()

type Notice = { kind: 'ok' | 'error'; text: string } | null

const elections = ref<Election[]>([])
const busy = ref(false)
const notice = ref<Notice>(null)
const creating = ref(false)
const form = reactive({ title: 'Bầu ban cán sự lớp', positions: [...DEFAULT_POSITIONS], newPosition: '' })
/** Chức danh đang gõ để thêm vào cuộc bầu chọn đã có, theo id cuộc bầu chọn */
const extra = reactive<Record<number, string>>({})

const errorText = (err: unknown) => (err instanceof AdminApiError ? err.message : 'Có lỗi xảy ra, thử lại sau')
const clean = (s: string) => s.split(/\s+/).filter(Boolean).join(' ')

async function load() {
  try {
    elections.value = await classElections(props.classId)
  } catch (err) {
    notice.value = { kind: 'error', text: errorText(err) }
  }
}

watch(() => props.classId, () => {
  notice.value = null
  creating.value = false
  load()
}, { immediate: true })

async function run(action: () => Promise<unknown>, okText: string) {
  busy.value = true
  notice.value = null
  try {
    await action()
    await load()
    notice.value = { kind: 'ok', text: okText }
    return true
  } catch (err) {
    notice.value = { kind: 'error', text: errorText(err) }
    return false
  } finally {
    busy.value = false
  }
}

function addDraftPosition() {
  const name = clean(form.newPosition)
  if (!name) return
  if (form.positions.some((p) => p.toLowerCase() === name.toLowerCase())) {
    notice.value = { kind: 'error', text: `Đã có chức danh "${name}"` }
    return
  }
  form.positions.push(name)
  form.newPosition = ''
}

async function create() {
  addDraftPosition()
  const title = clean(form.title)
  if (!title) return (notice.value = { kind: 'error', text: 'Nhập tên cuộc bầu chọn' })
  if (!form.positions.length) return (notice.value = { kind: 'error', text: 'Cần ít nhất một chức danh' })
  const ok = await run(() => createElection(props.classId, title, form.positions),
    `Đã mở "${title}" — phụ huynh lớp ${props.className} đã nhận thông báo để bầu thay con`)
  if (ok) {
    creating.value = false
    Object.assign(form, { title: 'Bầu ban cán sự lớp', positions: [...DEFAULT_POSITIONS], newPosition: '' })
  }
}

async function addTo(e: Election) {
  const name = clean(extra[e.id] ?? '')
  if (!name) return
  if (await run(() => addPosition(e.id, name), `Đã thêm chức danh "${name}"`)) extra[e.id] = ''
}

function removePosition(e: Election, p: ElectionPosition) {
  if (!confirm(`Xóa chức danh "${p.name}"? Các phiếu đã bầu cho chức danh này cũng bị xóa.`)) return
  run(() => deletePosition(e.id, p.id), `Đã xóa chức danh "${p.name}"`)
}

function toggle(e: Election) {
  const open = e.status === 'closed'
  if (!open && !confirm(`Đóng "${e.title}"? Phụ huynh sẽ không bầu được nữa và thấy kết quả.`)) return
  run(() => setElectionOpen(e.id, open), open ? `Đã mở lại "${e.title}"` : `Đã đóng "${e.title}" — phụ huynh đã thấy kết quả`)
}

function remove(e: Election) {
  if (!confirm(`Xóa "${e.title}" cùng toàn bộ phiếu bầu?`)) return
  run(() => deleteElection(e.id), `Đã xóa "${e.title}"`)
}

const pct = (votes: number, e: Election) => (e.voter_count ? Math.round((votes / e.voter_count) * 100) : 0)
</script>

<template>
  <div data-part="elections">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="flex items-center gap-1.5 text-sm font-medium"><Vote class="size-4 text-brand-600" /> Bầu chọn ({{ elections.length }})</h3>
      <button v-if="!readOnly && !creating" :disabled="busy" data-action="new-election"
        class="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-sm text-brand-700 hover:bg-brand-50" @click="creating = true">
        <Plus class="size-4" /> Tạo cuộc bầu chọn
      </button>
    </div>

    <p v-if="notice" role="status" data-notice="elections"
      :class="notice.kind === 'ok' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'"
      class="mt-2 rounded-lg px-3 py-2 text-sm">{{ notice.text }}</p>

    <!-- Tạo cuộc bầu chọn: tên + danh sách chức danh thêm / xóa tùy ý -->
    <form v-if="creating" class="mt-2 space-y-2 rounded-xl border border-brand-200 bg-brand-50/40 p-3" data-form="new-election" @submit.prevent="create">
      <input v-model="form.title" maxlength="80" aria-label="Tên cuộc bầu chọn" placeholder="vd Bầu ban cán sự lớp học kì 2"
        class="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500" />
      <div>
        <p class="text-xs text-slate-500">Chức danh cần bầu (bấm × để bỏ, gõ ô bên dưới để thêm):</p>
        <ul class="mt-1.5 flex flex-wrap gap-1.5">
          <li v-for="(p, i) in form.positions" :key="p" data-draft-position
            class="inline-flex items-center gap-1 rounded-full bg-white py-1 pl-3 pr-1 text-sm ring-1 ring-slate-200">
            {{ p }}
            <button type="button" :aria-label="`Bỏ chức danh ${p}`" class="rounded-full p-0.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
              @click="form.positions.splice(i, 1)"><X class="size-3.5" /></button>
          </li>
        </ul>
        <div class="mt-2 flex gap-2">
          <input v-model="form.newPosition" maxlength="40" aria-label="Thêm chức danh" placeholder="vd Lớp phó lao động, Tổ trưởng tổ 1, Sao đỏ"
            class="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm outline-none focus:border-brand-500"
            @keydown.enter.prevent="addDraftPosition" />
          <button type="button" :disabled="!form.newPosition.trim()" data-action="add-draft-position"
            class="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50" @click="addDraftPosition">Thêm</button>
        </div>
      </div>
      <p class="text-xs text-slate-500">Ứng viên là các bé trong lớp. Phụ huynh bầu thay con, mỗi bé 1 phiếu cho mỗi chức danh. Phiếu kín: cô chỉ thấy số phiếu.</p>
      <div class="flex justify-end gap-2">
        <button type="button" class="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm" @click="creating = false">Hủy</button>
        <button type="submit" :disabled="busy || (!form.positions.length && !form.newPosition.trim())"
          class="rounded-lg bg-brand-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-50">Mở bầu chọn</button>
      </div>
    </form>

    <ul v-if="elections.length" class="mt-2 space-y-3">
      <li v-for="e in elections" :key="e.id" :data-election="e.title" :data-status="e.status" class="rounded-xl border border-slate-200 p-3 text-sm">
        <div class="flex flex-wrap items-start justify-between gap-2">
          <div class="min-w-0">
            <p class="font-medium">{{ e.title }}</p>
            <p class="text-xs text-slate-500">
              <span :class="e.status === 'open' ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'"
                class="mr-1 rounded px-1.5 py-0.5 font-semibold" data-part="status">{{ e.status === 'open' ? 'Đang mở' : 'Đã đóng' }}</span>
              <span data-part="turnout">{{ e.voted_count }}/{{ e.voter_count }} bé đã bầu</span>
              · mở {{ shortDateTime(e.created_at) }}<template v-if="e.closed_at"> · đóng {{ shortDateTime(e.closed_at) }}</template>
            </p>
          </div>
          <div v-if="!readOnly" class="flex gap-1">
            <button :disabled="busy" :data-action="e.status === 'open' ? 'close' : 'reopen'"
              class="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs hover:bg-slate-50" @click="toggle(e)">
              <component :is="e.status === 'open' ? Lock : LockOpen" class="size-3.5" /> {{ e.status === 'open' ? 'Đóng & công bố' : 'Mở lại' }}
            </button>
            <button :disabled="busy" :aria-label="`Xóa ${e.title}`" class="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600" @click="remove(e)"><Trash2 class="size-4" /></button>
          </div>
        </div>

        <p v-if="!e.candidates.length" class="mt-2 text-slate-400">Lớp chưa có bé nào để bầu.</p>
        <div class="mt-2 grid gap-3 sm:grid-cols-2">
          <section v-for="p in e.positions" :key="p.id" :data-position="p.name" class="rounded-lg bg-slate-50 p-2.5">
            <div class="flex items-center justify-between gap-2">
              <h4 class="font-medium">{{ p.name }}</h4>
              <button v-if="!readOnly && e.positions.length > 1" :disabled="busy" :aria-label="`Xóa chức danh ${p.name}`"
                class="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600" @click="removePosition(e, p)"><X class="size-3.5" /></button>
            </div>
            <p v-if="leaders(p).length" class="mt-0.5 flex items-center gap-1 text-xs font-semibold text-amber-700" data-part="leader">
              <Crown class="size-3.5" /> {{ e.status === 'closed' ? 'Trúng cử' : 'Dẫn đầu' }}: {{ leaders(p).map((c) => c.nickname).join(', ') }}{{ leaders(p).length > 1 ? ' (hòa)' : '' }}
            </p>
            <ul class="mt-1.5 space-y-1">
              <li v-for="c in p.results ?? []" :key="c.id" :data-candidate="c.nickname" class="grid grid-cols-[6rem_1fr_2rem] items-center gap-2 text-xs">
                <span class="truncate">{{ c.nickname }}</span>
                <span class="h-2 rounded-full bg-white ring-1 ring-slate-200">
                  <span class="block h-full rounded-full bg-brand-500" :style="{ width: pct(c.votes, e) + '%' }" />
                </span>
                <span class="text-right font-medium tabular-nums" data-part="votes">{{ c.votes }}</span>
              </li>
            </ul>
          </section>
        </div>

        <form v-if="!readOnly" class="mt-2 flex gap-2" data-form="add-position" @submit.prevent="addTo(e)">
          <input v-model="extra[e.id]" maxlength="40" :aria-label="`Thêm chức danh cho ${e.title}`" placeholder="Thêm chức danh, vd Lớp phó lao động"
            class="min-w-0 flex-1 rounded-lg border border-slate-200 px-3 py-1.5 text-sm outline-none focus:border-brand-500" />
          <button type="submit" :disabled="busy || !(extra[e.id] ?? '').trim()"
            class="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-50"><Plus class="size-4" /> Thêm</button>
        </form>
      </li>
    </ul>
    <p v-else-if="!creating" class="mt-2 text-sm text-slate-400">
      {{ readOnly ? 'Lớp chưa có cuộc bầu chọn nào.' : 'Chưa có cuộc bầu chọn nào. Bấm "Tạo cuộc bầu chọn" để bầu lớp trưởng, lớp phó...' }}
    </p>
  </div>
</template>
