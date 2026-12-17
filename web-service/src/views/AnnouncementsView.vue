<script setup lang="ts">
// Thông báo & tin nhắn.
// - Phụ huynh: đọc thông báo của lớp con đang học và của nhà trường; gửi đơn xin nghỉ học / nhắn cô giáo của lớp con.
// - Giáo viên: viết thông báo cho lớp mình (nghỉ học, dạy bù, học online, bài tập...) hoặc gửi riêng phụ huynh
//   từng bé (tìm theo tên bé), đọc thông báo của admin,
//   đọc và trả lời tin nhắn / đơn xin nghỉ của phụ huynh trong lớp.
// - Admin: viết cho tất cả / riêng giáo viên / riêng phụ huynh / một lớp; xem mọi tin.
// Chỉ chữ, không ảnh (brief: dashboard không nhận ảnh).
import { computed, onMounted, reactive, ref } from 'vue'
import {
  CalendarOff, CalendarPlus, CalendarX, ClipboardList, Megaphone, MessageSquare, RefreshCw, Search, Send, Trash2, Video, X,
} from 'lucide-vue-next'
import { AdminApiError } from '@/api/admin'
import { ROLE_LABEL } from '@/api/auth'
import {
  AUDIENCE_LABEL, CATEGORY_LABEL, createAnnouncement, deleteAnnouncement, listAnnouncements, markAnnouncementsRead,
  replyAnnouncement, type Announcement, type AnnouncementCategory,
} from '@/api/announcements'
import { listClasses, listStudents, shortDate, shortDateTime, type SchoolClass, type Student } from '@/api/family'
import { auth } from '@/stores/auth'
import { announcements as unreadStore } from '@/stores/announcements'

type Notice = { kind: 'ok' | 'error'; text: string } | null

const CATEGORY_ICON = {
  nghi_hoc: CalendarX, day_bu: CalendarPlus, hoc_online: Video, bai_tap: ClipboardList, khac: Megaphone, xin_nghi: CalendarOff,
}
const CATEGORY_STYLE: Record<AnnouncementCategory, string> = {
  nghi_hoc: 'bg-rose-50 text-rose-700',
  day_bu: 'bg-amber-50 text-amber-700',
  hoc_online: 'bg-sky-50 text-sky-700',
  bai_tap: 'bg-violet-50 text-violet-700',
  khac: 'bg-slate-100 text-slate-700',
  xin_nghi: 'bg-orange-50 text-orange-700',
}
const STAFF_CATEGORIES: AnnouncementCategory[] = ['nghi_hoc', 'day_bu', 'hoc_online', 'bai_tap', 'khac']
/** Phụ huynh: xin nghỉ học hoặc nhắn cô giáo chuyện khác */
const PARENT_CATEGORIES = [
  { value: 'xin_nghi' as const, label: 'Xin nghỉ học', icon: CalendarOff },
  { value: 'khac' as const, label: 'Nhắn cô giáo', icon: MessageSquare },
]

const items = ref<Announcement[]>([])
/** Tin chưa đọc lúc mở trang (giữ nhãn "Mới" dù đã đánh dấu đọc trên server) */
const freshIds = ref<Set<number>>(new Set())
const classes = ref<SchoolClass[]>([])
const children = ref<Student[]>([])
const loading = ref(true)
const busy = ref(false)
const notice = ref<Notice>(null)
const tab = ref<'all' | 'received' | 'sent'>('all')
const replyDraft = reactive<Record<number, string>>({})

const isAdmin = computed(() => auth.role === 'admin')
const isParent = computed(() => auth.role === 'phu_huynh')

const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10)

/** Ô "Gửi tới" của giáo viên / admin: 'class:<id>' hoặc một nhóm của admin */
const form = reactive({ category: 'nghi_hoc' as AnnouncementCategory, target: '', title: '', body: '' })
/** Gửi riêng: các bé đã chọn (tìm theo biệt danh trong lớp của giáo viên; admin: mọi bé) */
const allStudents = ref<Student[]>([])
const picked = ref<Student[]>([])
const studentQuery = ref('')
const fold = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/gi, 'd').toLowerCase().trim()
const studentMatches = computed(() => {
  const q = fold(studentQuery.value)
  if (!q) return []
  const chosen = new Set(picked.value.map((s) => s.id))
  return allStudents.value.filter((s) => !chosen.has(s.id) && fold(s.nickname).includes(q)).slice(0, 8)
})
function pickStudent(s: Student) {
  picked.value = [...picked.value, s]
  studentQuery.value = ''
}
const canSend = computed(
  () => !busy.value && form.target !== '' && form.title.trim() !== '' && (form.target !== 'rieng' || picked.value.length > 0),
)

/** Phụ huynh: chọn "con – lớp", loại tin, ngày nghỉ, nội dung */
const parentForm = reactive({ kind: 'xin_nghi' as 'xin_nghi' | 'khac', pick: '', date: today(), body: '' })
const childClassOptions = computed(() =>
  children.value.flatMap((s) => s.classes.map((c) => ({ value: `${s.id}:${c.id}`, label: `Bé ${s.nickname} – lớp ${c.name}`, nickname: s.nickname }))),
)
const canSendParent = computed(
  () => !busy.value && parentForm.pick !== '' && parentForm.body.trim() !== '' && (parentForm.kind !== 'xin_nghi' || parentForm.date !== ''),
)

const shown = computed(() =>
  items.value.filter((a) => (tab.value === 'sent' ? a.mine : tab.value === 'received' ? !a.mine : true)),
)

const errorText = (err: unknown) => (err instanceof AdminApiError ? err.message : 'Có lỗi xảy ra, thử lại sau')
const fullDate = (d: string) => `${shortDate(d)}/${d.slice(0, 4)}`

function targetLabel(a: Announcement) {
  if (a.audience === 'giao_vien_lop') return `Giáo viên lớp ${a.class_name}`
  if (a.audience === 'rieng') return `Riêng phụ huynh bé ${a.student_nickname}`
  return a.audience === 'lop' ? `Lớp ${a.class_name}` : AUDIENCE_LABEL[a.audience]
}

function iconFor(a: Announcement) {
  return a.audience === 'giao_vien_lop' && a.category === 'khac' ? MessageSquare : CATEGORY_ICON[a.category]
}

function labelFor(a: Announcement) {
  return a.audience === 'giao_vien_lop' && a.category === 'khac' ? 'Tin nhắn phụ huynh' : CATEGORY_LABEL[a.category]
}

async function load() {
  loading.value = true
  try {
    const [list, cls, kids] = await Promise.all([
      listAnnouncements(),
      isParent.value ? Promise.resolve([]) : listClasses(),
      listStudents(),
    ])
    items.value = list
    classes.value = cls
    if (isParent.value) children.value = kids
    else allStudents.value = kids
    if (!form.target) form.target = isAdmin.value ? 'tat_ca' : cls.length ? `class:${cls[0].id}` : ''
    if (!parentForm.pick && childClassOptions.value.length) parentForm.pick = childClassOptions.value[0].value
    freshIds.value = new Set([...freshIds.value, ...list.filter((a) => !a.is_read).map((a) => a.id)])
    if (list.some((a) => !a.is_read)) await markAnnouncementsRead()
    unreadStore.unread = 0
  } catch (err) {
    notice.value = { kind: 'error', text: errorText(err) }
  } finally {
    loading.value = false
  }
}

async function run(action: () => Promise<void>) {
  busy.value = true
  notice.value = null
  try {
    await action()
  } catch (err) {
    notice.value = { kind: 'error', text: errorText(err) }
  } finally {
    busy.value = false
  }
}

function send() {
  if (!canSend.value) return
  if (form.target === 'rieng') return sendPrivate()
  const isClass = form.target.startsWith('class:')
  return run(async () => {
    const created = await createAnnouncement({
      category: form.category,
      audience: isClass ? 'lop' : (form.target as 'tat_ca' | 'giao_vien' | 'phu_huynh'),
      class_id: isClass ? Number(form.target.slice(6)) : null,
      title: form.title.trim(),
      body: form.body.trim(),
    })
    items.value = [created, ...items.value]
    form.title = ''
    form.body = ''
    notice.value = { kind: 'ok', text: `Đã gửi thông báo tới ${targetLabel(created).toLowerCase()}` }
  })
}

/** Gửi riêng: mỗi bé một thông báo, chỉ phụ huynh của bé đó thấy */
function sendPrivate() {
  const targets = picked.value
  return run(async () => {
    for (const s of targets) {
      const created = await createAnnouncement({
        category: form.category, audience: 'rieng', class_id: null, student_id: s.id,
        title: form.title.trim(), body: form.body.trim(),
      })
      items.value = [created, ...items.value]
    }
    form.title = ''
    form.body = ''
    picked.value = []
    notice.value = { kind: 'ok', text: `Đã gửi riêng cho phụ huynh ${targets.map((s) => 'bé ' + s.nickname).join(', ')}` }
  })
}

function sendParent() {
  if (!canSendParent.value) return
  const [studentId, classId] = parentForm.pick.split(':').map(Number)
  const nickname = childClassOptions.value.find((o) => o.value === parentForm.pick)?.nickname ?? ''
  const absence = parentForm.kind === 'xin_nghi'
  return run(async () => {
    const created = await createAnnouncement({
      category: parentForm.kind,
      audience: 'giao_vien_lop',
      class_id: classId,
      student_id: studentId,
      absent_date: absence ? parentForm.date : null,
      title: absence ? `Xin nghỉ học cho bé ${nickname} ngày ${fullDate(parentForm.date)}` : `Tin nhắn của phụ huynh bé ${nickname}`,
      body: parentForm.body.trim(),
    })
    items.value = [created, ...items.value]
    parentForm.body = ''
    notice.value = { kind: 'ok', text: `Đã gửi tới giáo viên lớp ${created.class_name}` }
  })
}

function sendReply(a: Announcement) {
  const text = (replyDraft[a.id] ?? '').trim()
  if (!text) return
  return run(async () => {
    const updated = await replyAnnouncement(a.id, text)
    items.value = items.value.map((x) => (x.id === a.id ? updated : x))
    delete replyDraft[a.id]
  })
}

function remove(a: Announcement) {
  const what = a.audience === 'giao_vien_lop' ? 'tin nhắn' : 'thông báo'
  if (!confirm(`Xóa ${what} "${a.title}"? Người nhận sẽ không còn thấy ${what} này.`)) return
  return run(async () => {
    await deleteAnnouncement(a.id)
    items.value = items.value.filter((x) => x.id !== a.id)
  })
}

onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-4xl p-4 sm:p-6 lg:p-8">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-2xl font-bold tracking-tight">Thông báo</h1>
        <p class="mt-1 text-sm text-slate-500">
          <template v-if="isParent">Thông báo của cô giáo và nhà trường. Xin nghỉ học hoặc nhắn cô giáo của lớp con ngay tại đây.</template>
          <template v-else-if="isAdmin">Gửi thông báo cho mọi người, riêng giáo viên, riêng phụ huynh hoặc một lớp; xem mọi tin.</template>
          <template v-else>Báo nghỉ học, dạy bù, học online, bài tập về nhà... cho phụ huynh; đọc và trả lời đơn xin nghỉ, tin nhắn của phụ huynh.</template>
        </p>
      </div>
      <button class="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Tải lại" @click="load"><RefreshCw class="size-4" /></button>
    </div>

    <p v-if="notice" role="status" :class="notice.kind === 'ok' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'"
      class="mt-4 rounded-lg px-3 py-2 text-sm">{{ notice.text }}</p>

    <!-- Phụ huynh: xin nghỉ học / nhắn cô giáo -->
    <section v-if="isParent" class="mt-5 rounded-2xl border border-slate-200 bg-white p-5" data-section="compose">
      <h2 class="font-semibold">Nhắn cô giáo</h2>
      <p v-if="!loading && !childClassOptions.length" class="mt-2 text-sm text-slate-500">
        Con chưa vào lớp nào. <RouterLink to="/con-cua-toi" class="text-brand-600 underline">Nhập mã lớp ở "Con của tôi"</RouterLink> để nhắn được cô giáo.
      </p>
      <form v-else class="mt-3 space-y-3" @submit.prevent="sendParent">
        <fieldset>
          <legend class="text-xs font-medium text-slate-500">Loại tin</legend>
          <div class="mt-1.5 flex flex-wrap gap-2">
            <label v-for="c in PARENT_CATEGORIES" :key="c.value" :data-category="c.value"
              :class="parentForm.kind === c.value ? 'border-brand-500 bg-brand-50 text-brand-700' : 'border-slate-200 text-slate-600 hover:bg-slate-50'"
              class="flex cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1 text-sm">
              <input v-model="parentForm.kind" type="radio" name="kind" :value="c.value" class="sr-only" />
              <component :is="c.icon" class="size-4" />{{ c.label }}
            </label>
          </div>
        </fieldset>
        <div class="grid gap-3 sm:grid-cols-2">
          <label class="block">
            <span class="text-xs font-medium text-slate-500">Gửi cô giáo của</span>
            <select v-model="parentForm.pick" data-field="child-class"
              class="mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500">
              <option v-for="o in childClassOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
            </select>
          </label>
          <label v-if="parentForm.kind === 'xin_nghi'" class="block">
            <span class="text-xs font-medium text-slate-500">Ngày xin nghỉ</span>
            <input v-model="parentForm.date" type="date" required data-field="date"
              class="mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500" />
          </label>
        </div>
        <label class="block">
          <span class="text-xs font-medium text-slate-500">{{ parentForm.kind === 'xin_nghi' ? 'Lý do' : 'Nội dung' }}</span>
          <textarea v-model="parentForm.body" maxlength="2000" rows="3" data-field="body"
            :placeholder="parentForm.kind === 'xin_nghi' ? 'vd: Con bị sốt, xin cô cho con nghỉ một buổi.' : 'vd: Cô ơi, tuần này con có cần mang thêm sách gì không ạ?'"
            class="mt-1 block w-full resize-y rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        </label>
        <div class="flex justify-end">
          <button type="submit" :disabled="!canSendParent"
            class="flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-50">
            <Send class="size-4" />{{ parentForm.kind === 'xin_nghi' ? 'Gửi đơn xin nghỉ' : 'Gửi tin nhắn' }}
          </button>
        </div>
      </form>
    </section>

    <!-- Giáo viên / admin: viết thông báo -->
    <section v-else class="mt-5 rounded-2xl border border-slate-200 bg-white p-5" data-section="compose">
      <h2 class="font-semibold">Viết thông báo</h2>
      <p v-if="!isAdmin && !classes.length && !loading" class="mt-2 text-sm text-slate-500">
        Bạn chưa có lớp nào. <RouterLink to="/lop-hoc" class="text-brand-600 underline">Tạo lớp ở "Lớp của tôi"</RouterLink> rồi quay lại gửi thông báo.
      </p>
      <form v-else class="mt-3 space-y-3" @submit.prevent="send">
        <fieldset>
          <legend class="text-xs font-medium text-slate-500">Loại thông báo</legend>
          <div class="mt-1.5 flex flex-wrap gap-2">
            <label v-for="c in STAFF_CATEGORIES" :key="c" :data-category="c"
              :class="form.category === c ? 'border-brand-500 bg-brand-50 text-brand-700' : 'border-slate-200 text-slate-600 hover:bg-slate-50'"
              class="flex cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1 text-sm">
              <input v-model="form.category" type="radio" name="category" :value="c" class="sr-only" />
              <component :is="CATEGORY_ICON[c]" class="size-4" />{{ CATEGORY_LABEL[c] }}
            </label>
          </div>
        </fieldset>
        <label class="block">
          <span class="text-xs font-medium text-slate-500">Gửi tới</span>
          <select v-model="form.target" data-field="target"
            class="mt-1 block w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500">
            <template v-if="isAdmin">
              <option value="tat_ca">{{ AUDIENCE_LABEL.tat_ca }}</option>
              <option value="giao_vien">{{ AUDIENCE_LABEL.giao_vien }}</option>
              <option value="phu_huynh">{{ AUDIENCE_LABEL.phu_huynh }}</option>
            </template>
            <option v-for="c in classes" :key="c.id" :value="`class:${c.id}`">
              Phụ huynh lớp {{ c.name }} ({{ c.student_count }} bé){{ isAdmin ? ` · GV ${c.teacher_username}` : '' }}
            </option>
            <option value="rieng">Riêng phụ huynh từng bé (tìm theo tên bé)</option>
          </select>
        </label>

        <!-- Gửi riêng: tìm bé theo biệt danh, chọn một hoặc nhiều bé -->
        <div v-if="form.target === 'rieng'" data-part="private">
          <span class="text-xs font-medium text-slate-500">Gửi riêng cho phụ huynh của</span>
          <div v-if="picked.length" class="mt-1.5 flex flex-wrap gap-1.5">
            <span v-for="s in picked" :key="s.id" :data-picked="s.nickname"
              class="flex items-center gap-1 rounded-full bg-brand-50 py-0.5 pl-2.5 pr-1 text-sm text-brand-700">
              Bé {{ s.nickname }}
              <button type="button" class="rounded-full p-0.5 hover:bg-brand-100" :aria-label="`Bỏ bé ${s.nickname}`"
                @click="picked = picked.filter((x) => x.id !== s.id)"><X class="size-3.5" /></button>
            </span>
          </div>
          <div class="relative mt-1.5">
            <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
            <input v-model="studentQuery" data-field="student-search" autocomplete="off"
              :placeholder="allStudents.length ? 'Gõ tên bé, vd Bin' : 'Lớp của bạn chưa có bé nào'"
              :disabled="!allStudents.length" aria-label="Tìm bé theo tên"
              class="block w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm outline-none focus:border-brand-500 disabled:bg-slate-50"
              @keydown.enter.prevent="studentMatches[0] && pickStudent(studentMatches[0])" />
            <ul v-if="studentMatches.length" role="listbox"
              class="absolute inset-x-0 top-full z-10 mt-1 max-h-60 overflow-auto rounded-lg border border-slate-200 bg-white py-1 shadow-lg">
              <li v-for="s in studentMatches" :key="s.id" role="option" :aria-selected="false" :data-match="s.nickname">
                <button type="button" class="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-sm hover:bg-slate-50"
                  @click="pickStudent(s)">
                  <span>Bé <b>{{ s.nickname }}</b></span>
                  <span class="truncate text-xs text-slate-400">{{ s.classes.map((c) => 'lớp ' + c.name).join(', ') || 'chưa vào lớp' }}</span>
                </button>
              </li>
            </ul>
            <p v-else-if="studentQuery.trim()" class="mt-1 text-xs text-slate-400">Không tìm thấy bé nào tên "{{ studentQuery }}".</p>
          </div>
        </div>
        <label class="block">
          <span class="text-xs font-medium text-slate-500">Tiêu đề</span>
          <input v-model="form.title" maxlength="120" data-field="title" placeholder="vd: Lớp nghỉ học thứ Sáu 19/12"
            class="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        </label>
        <label class="block">
          <span class="text-xs font-medium text-slate-500">Nội dung (không bắt buộc)</span>
          <textarea v-model="form.body" maxlength="2000" rows="4" data-field="body"
            placeholder="vd: Thứ Sáu trường họp hội đồng, các con nghỉ học. Thứ Bảy dạy bù buổi sáng."
            class="mt-1 block w-full resize-y rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        </label>
        <div class="flex justify-end">
          <button type="submit" :disabled="!canSend"
            class="flex items-center gap-2 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-50">
            <Send class="size-4" />Gửi thông báo
          </button>
        </div>
      </form>
    </section>

    <!-- Danh sách -->
    <div class="mt-6 flex gap-1 border-b border-slate-200" role="tablist">
      <button v-for="t in ([['all', 'Tất cả'], ['received', 'Đã nhận'], ['sent', 'Đã gửi']] as const)" :key="t[0]"
        role="tab" :aria-selected="tab === t[0]" :data-tab="t[0]"
        :class="tab === t[0] ? 'border-brand-600 text-brand-700' : 'border-transparent text-slate-500 hover:text-slate-700'"
        class="-mb-px border-b-2 px-3 py-2 text-sm font-medium" @click="tab = t[0]">{{ t[1] }}</button>
    </div>

    <p v-if="loading" class="mt-5 text-sm text-slate-400">Đang tải...</p>
    <p v-else-if="!shown.length" class="mt-5 rounded-2xl border border-dashed border-slate-200 bg-white px-5 py-8 text-center text-sm text-slate-400">
      {{ tab === 'sent' ? 'Bạn chưa gửi tin nào.' : 'Chưa có thông báo nào.' }}
    </p>
    <ul v-else class="mt-4 space-y-3">
      <li v-for="a in shown" :key="a.id" :data-announcement="a.title"
        :class="freshIds.has(a.id) ? 'border-brand-200 ring-1 ring-brand-100' : 'border-slate-200'"
        class="rounded-2xl border bg-white p-4 sm:p-5">
        <div class="flex items-start gap-3">
          <span :class="CATEGORY_STYLE[a.category]" class="grid size-9 shrink-0 place-items-center rounded-xl">
            <component :is="iconFor(a)" class="size-4" />
          </span>
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span :class="CATEGORY_STYLE[a.category]" class="rounded-md px-2 py-0.5 text-xs font-semibold">{{ labelFor(a) }}</span>
              <span v-if="freshIds.has(a.id)" class="rounded-md bg-brand-600 px-2 py-0.5 text-xs font-semibold text-white" data-part="new">
                {{ a.mine && a.reply ? 'Cô đã trả lời' : 'Mới' }}
              </span>
              <span class="text-xs text-slate-400">{{ shortDateTime(a.created_at) }}</span>
            </div>
            <h3 class="mt-1.5 break-words font-semibold">{{ a.title }}</h3>
            <p v-if="a.absent_date" class="mt-0.5 text-sm text-slate-600" data-part="absent">
              Bé <b>{{ a.student_nickname }}</b> xin nghỉ ngày <b>{{ fullDate(a.absent_date) }}</b>
            </p>
            <p v-if="a.body" class="mt-1 whitespace-pre-line break-words text-sm text-slate-600">{{ a.body }}</p>
            <p class="mt-2 text-xs text-slate-500">
              {{ a.mine ? 'Bạn' : `${ROLE_LABEL[a.author_role]} ${a.author_name}` }} → {{ targetLabel(a) }}
            </p>

            <!-- Trả lời của giáo viên cho tin nhắn / đơn xin nghỉ -->
            <div v-if="a.reply" class="mt-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800" data-part="reply">
              <span class="font-semibold">Giáo viên trả lời</span>
              <span v-if="a.replied_at" class="text-xs text-emerald-700/70"> · {{ shortDateTime(a.replied_at) }}</span>
              <p class="whitespace-pre-line break-words">{{ a.reply }}</p>
            </div>
            <form v-if="a.can_reply" class="mt-2 flex gap-2" @submit.prevent="sendReply(a)">
              <input v-model="replyDraft[a.id]" maxlength="1000" :aria-label="`Trả lời ${a.title}`"
                :placeholder="a.reply ? 'Sửa câu trả lời...' : a.category === 'xin_nghi' ? 'vd: Cô đã nhận, chúc con mau khỏe.' : 'Trả lời phụ huynh...'"
                class="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm outline-none focus:border-brand-500" />
              <button type="submit" :disabled="busy || !(replyDraft[a.id] ?? '').trim()"
                class="rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">Trả lời</button>
            </form>
          </div>
          <button v-if="a.mine || isAdmin" :disabled="busy" :aria-label="`Xóa ${a.title}`"
            class="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600" @click="remove(a)"><Trash2 class="size-4" /></button>
        </div>
      </li>
    </ul>
  </div>
</template>
