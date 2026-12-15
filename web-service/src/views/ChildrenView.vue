<script setup lang="ts">
// Trang phụ huynh: tạo hồ sơ con (biệt danh + khối lớp), ghép robot bằng mã ghép, vào lớp bằng mã lớp của giáo viên;
// mỗi bé có 5 tab: thống kê cảnh báo 7 ngày, câu hỏi con đã hỏi robot (kèm câu trả lời), bài tập (gõ bài làm của con
// rồi mới bấm Nộp — chỉ chữ, không ảnh, theo brief), bầu chọn ban cán sự lớp (bầu thay con), hoạt động gần đây.
// Phụ huynh chỉ thấy con của mình (backend lọc theo tài khoản).
import { onMounted, reactive, ref } from 'vue'
import { Bot, GraduationCap, MessageCircleQuestion, Pencil, Plus, RefreshCw, Trash2, X } from 'lucide-vue-next'
import ChildElections from '@/components/ChildElections.vue'
import ChildStatsPanel from '@/components/ChildStatsPanel.vue'
import { AdminApiError } from '@/api/admin'
import {
  childHomework, childQuestions, childStats, createStudent, deleteStudent, isOverdue, joinClass, leaveClass, listStudents, pairRobot,
  shortDate, shortDateTime, studentEvents, submitHomework, unpairRobot, updateStudent, withdrawHomework,
  type ChildHomework, type ChildStats, type Student, type StudentEvents, type StudentQuestion,
} from '@/api/family'

type Tab = 'stats' | 'questions' | 'homework' | 'elections' | 'activity'
const TABS: { key: Tab; label: string }[] = [
  { key: 'stats', label: 'Thống kê cảnh báo' },
  { key: 'questions', label: 'Câu hỏi của con' },
  { key: 'homework', label: 'Bài tập' },
  { key: 'elections', label: 'Bầu chọn' },
  { key: 'activity', label: 'Hoạt động' },
]

type Notice = { kind: 'ok' | 'error'; text: string } | null

const children = ref<Student[]>([])
const activity = ref<Record<number, StudentEvents>>({})
const stats = ref<Record<number, ChildStats>>({})
const homework = ref<Record<number, ChildHomework[]>>({})
const questions = ref<Record<number, StudentQuestion[]>>({})
const MODE_LABEL: Record<string, string> = { GIAI_TOAN: 'Giải toán', DAY_HOC: 'Học bài', THAC_MAC: 'Thắc mắc' }
const tab = reactive<Record<number, Tab>>({})
const loading = ref(true)
const busy = ref(false)
const notice = ref<Notice>(null)
const form = reactive({ nickname: '', grade: 1 })
const editing = ref<number | null>(null)
const editForm = reactive({ nickname: '', grade: 1 })
const pairCode = reactive<Record<number, string>>({})
const joinCode = reactive<Record<number, string>>({})

const errorText = (err: unknown) => (err instanceof AdminApiError ? err.message : 'Có lỗi xảy ra, thử lại sau')

async function load() {
  loading.value = true
  try {
    children.value = await listStudents()
    const results = await Promise.all(
      children.value.map((c) =>
        Promise.all([studentEvents(c.id, 10), childStats(c.id), childHomework(c.id), childQuestions(c.id)]),
      ),
    )
    activity.value = Object.fromEntries(children.value.map((c, i) => [c.id, results[i][0]]))
    stats.value = Object.fromEntries(children.value.map((c, i) => [c.id, results[i][1]]))
    homework.value = Object.fromEntries(children.value.map((c, i) => [c.id, results[i][2]]))
    questions.value = Object.fromEntries(children.value.map((c, i) => [c.id, results[i][3]]))
  } catch (err) {
    notice.value = { kind: 'error', text: errorText(err) }
  } finally {
    loading.value = false
  }
}

async function run(action: () => Promise<unknown>, okText: string) {
  busy.value = true
  notice.value = null
  try {
    await action()
    await load() // tải lại trước rồi mới báo, để thông báo khớp với thẻ
    notice.value = { kind: 'ok', text: okText }
    return true
  } catch (err) {
    notice.value = { kind: 'error', text: errorText(err) }
    return false
  } finally {
    busy.value = false
  }
}

async function addChild() {
  const nickname = form.nickname.trim()
  if (!nickname) return (notice.value = { kind: 'error', text: 'Nhập biệt danh của con' })
  if (await run(() => createStudent({ nickname, grade: form.grade }), `Đã thêm hồ sơ "${nickname}"`)) form.nickname = ''
}

function startEdit(c: Student) {
  editing.value = c.id
  Object.assign(editForm, { nickname: c.nickname, grade: c.grade })
}

async function saveEdit(c: Student) {
  const nickname = editForm.nickname.trim()
  if (!nickname) return (notice.value = { kind: 'error', text: 'Biệt danh không được để trống' })
  if (await run(() => updateStudent(c.id, { nickname, grade: editForm.grade }), 'Đã lưu thay đổi')) editing.value = null
}

function removeChild(c: Student) {
  if (!confirm(`Xóa hồ sơ "${c.nickname}"? Lịch sử học của bé sẽ không còn gắn với hồ sơ này.`)) return
  run(() => deleteStudent(c.id), `Đã xóa hồ sơ "${c.nickname}"`)
}

async function pair(c: Student) {
  const code = (pairCode[c.id] ?? '').trim()
  if (!code) return (notice.value = { kind: 'error', text: 'Nhập mã ghép in trên nhãn robot' })
  if (await run(() => pairRobot(c.id, code), `Đã ghép robot với "${c.nickname}"`)) pairCode[c.id] = ''
}

function unpair(c: Student) {
  if (!confirm(`Bỏ ghép robot "${c.robot?.name}" khỏi "${c.nickname}"?`)) return
  run(() => unpairRobot(c.id), 'Đã bỏ ghép robot')
}

async function join(c: Student) {
  const code = (joinCode[c.id] ?? '').trim()
  if (!code) return (notice.value = { kind: 'error', text: 'Nhập mã lớp do giáo viên gửi' })
  if (await run(() => joinClass(c.id, code), `Đã cho "${c.nickname}" vào lớp`)) joinCode[c.id] = ''
}

function leave(c: Student, classId: number, className: string) {
  if (!confirm(`Rút "${c.nickname}" khỏi lớp ${className}?`)) return
  run(() => leaveClass(c.id, classId), `Đã rút khỏi lớp ${className}`)
}

const STATUS = {
  todo: { label: 'Chưa nộp', cls: 'bg-amber-50 text-amber-700' },
  submitted: { label: 'Đã nộp', cls: 'bg-sky-50 text-sky-700' },
  reviewed: { label: 'Đã nhận xét', cls: 'bg-emerald-50 text-emerald-700' },
} as const

const pendingCount = (id: number) => (homework.value[id] ?? []).filter((h) => h.status === 'todo').length
// Bài làm đang gõ, theo khóa "bé-bài"; editingHw = bài đã nộp đang được sửa lại
const drafts = reactive<Record<string, string>>({})
const editingHw = ref<string | null>(null)
const hwKey = (c: Student, h: ChildHomework) => `${c.id}-${h.id}`
const showForm = (c: Student, h: ChildHomework) => h.status === 'todo' || editingHw.value === hwKey(c, h)

function editSubmission(c: Student, h: ChildHomework) {
  drafts[hwKey(c, h)] = h.answer
  editingHw.value = hwKey(c, h)
}

async function submit(c: Student, h: ChildHomework) {
  const key = hwKey(c, h)
  const answer = (drafts[key] ?? '').trim()
  if (!answer) return (notice.value = { kind: 'error', text: 'Gõ bài làm của con trước khi nộp' })
  const again = h.status === 'submitted'
  if (await run(() => submitHomework(c.id, h.id, answer), again ? `Đã nộp lại "${h.title}"` : `Đã nộp bài "${h.title}"`)) {
    delete drafts[key]
    editingHw.value = null
  }
  tab[c.id] = 'homework'
}

async function withdraw(c: Student, h: ChildHomework) {
  if (!confirm(`Rút bài đã nộp "${h.title}"? Giáo viên sẽ không thấy bài này nữa cho tới khi nộp lại.`)) return
  await run(() => withdrawHomework(c.id, h.id), `Đã rút bài "${h.title}"`)
  tab[c.id] = 'homework'
}

onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-4xl space-y-5 p-4 sm:p-6 lg:p-8">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-2xl font-bold tracking-tight">Con của tôi</h1>
        <p class="mt-1 text-sm text-slate-500">
          Chỉ dùng biệt danh (không tên thật, không ảnh). Ghép robot bằng mã trên nhãn robot, vào lớp bằng mã giáo viên gửi.
        </p>
      </div>
      <button class="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Tải lại" @click="load"><RefreshCw class="size-4" /></button>
    </div>

    <form class="flex flex-wrap gap-2 rounded-2xl border border-slate-200 bg-white p-4" data-form="add-child" @submit.prevent="addChild">
      <input v-model="form.nickname" maxlength="30" placeholder="Biệt danh của con, vd Bin" aria-label="Biệt danh của con"
        class="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500 sm:w-auto sm:flex-1" />
      <select v-model.number="form.grade" aria-label="Khối lớp"
        class="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500">
        <option v-for="g in 5" :key="g" :value="g">Lớp {{ g }}</option>
      </select>
      <button type="submit" :disabled="busy"
        class="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60">
        <Plus class="size-4" /> Thêm con
      </button>
    </form>

    <p v-if="notice" role="status" data-notice="children"
      :class="notice.kind === 'ok' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'"
      class="rounded-lg px-3 py-2 text-sm">{{ notice.text }}</p>

    <p v-if="loading && !children.length" class="py-8 text-center text-sm text-slate-400">Đang tải...</p>
    <p v-else-if="!children.length" class="rounded-2xl border border-dashed border-slate-300 py-10 text-center text-sm text-slate-500">
      Chưa có hồ sơ nào. Thêm biệt danh của con ở ô phía trên để bắt đầu.
    </p>

    <article v-for="c in children" :key="c.id" :data-child="c.nickname" class="rounded-2xl border border-slate-200 bg-white p-5">
      <!-- Tên + sửa / xóa -->
      <div v-if="editing !== c.id" class="flex items-start justify-between gap-3">
        <div>
          <h2 class="text-lg font-semibold">{{ c.nickname }}</h2>
          <p class="text-sm text-slate-500">Lớp {{ c.grade }}</p>
        </div>
        <div class="flex gap-1">
          <button :disabled="busy" aria-label="Sửa hồ sơ" class="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" @click="startEdit(c)"><Pencil class="size-4" /></button>
          <button :disabled="busy" aria-label="Xóa hồ sơ" class="rounded-lg p-1.5 text-rose-600 hover:bg-rose-50" @click="removeChild(c)"><Trash2 class="size-4" /></button>
        </div>
      </div>
      <form v-else class="flex flex-wrap gap-2" @submit.prevent="saveEdit(c)">
        <input v-model="editForm.nickname" maxlength="30" aria-label="Biệt danh mới"
          class="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500 sm:w-auto sm:flex-1" />
        <select v-model.number="editForm.grade" aria-label="Khối lớp mới" class="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm">
          <option v-for="g in 5" :key="g" :value="g">Lớp {{ g }}</option>
        </select>
        <button type="submit" :disabled="busy" class="rounded-lg bg-brand-600 px-3 py-2 text-sm font-medium text-white">Lưu</button>
        <button type="button" class="rounded-lg border border-slate-200 px-3 py-2 text-sm" @click="editing = null">Hủy</button>
      </form>

      <div class="mt-4 grid gap-4 sm:grid-cols-2">
        <!-- Robot -->
        <section class="rounded-xl bg-slate-50 p-3" data-part="robot">
          <h3 class="flex items-center gap-1.5 text-sm font-medium"><Bot class="size-4 text-brand-600" /> Robot</h3>
          <div v-if="c.robot" class="mt-2 flex items-center justify-between gap-2 text-sm">
            <span>Đang dùng <b>{{ c.robot.name }}</b></span>
            <button :disabled="busy" class="rounded-lg px-2 py-1 text-xs text-slate-600 hover:bg-slate-200" @click="unpair(c)">Bỏ ghép</button>
          </div>
          <form v-else class="mt-2 flex gap-2" @submit.prevent="pair(c)">
            <input v-model="pairCode[c.id]" maxlength="16" placeholder="Mã ghép, vd K7P2M9QX" aria-label="Mã ghép robot" autocomplete="off"
              class="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-mono text-sm uppercase outline-none placeholder:font-sans placeholder:normal-case focus:border-brand-500" />
            <button type="submit" :disabled="busy" class="rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-white">Ghép</button>
          </form>
        </section>

        <!-- Lớp học -->
        <section class="rounded-xl bg-slate-50 p-3" data-part="classes">
          <h3 class="flex items-center gap-1.5 text-sm font-medium"><GraduationCap class="size-4 text-brand-600" /> Lớp học</h3>
          <ul v-if="c.classes.length" class="mt-2 flex flex-wrap gap-1.5">
            <li v-for="k in c.classes" :key="k.id" class="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 text-sm ring-1 ring-slate-200">
              {{ k.name }}
              <button :disabled="busy" :aria-label="`Rút khỏi lớp ${k.name}`" class="text-slate-400 hover:text-rose-600" @click="leave(c, k.id, k.name)"><X class="size-3.5" /></button>
            </li>
          </ul>
          <form class="mt-2 flex gap-2" @submit.prevent="join(c)">
            <input v-model="joinCode[c.id]" maxlength="16" placeholder="Mã lớp, vd 4KD8TN" aria-label="Mã lớp" autocomplete="off"
              class="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-mono text-sm uppercase outline-none placeholder:font-sans placeholder:normal-case focus:border-brand-500" />
            <button type="submit" :disabled="busy" class="rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-white">Vào lớp</button>
          </form>
        </section>
      </div>

      <!-- Tab: thống kê / bài tập / hoạt động -->
      <div class="mt-4 flex gap-1 overflow-x-auto border-b border-slate-200" role="tablist">
        <button v-for="t in TABS" :key="t.key" role="tab" :data-tab="t.key" :aria-selected="(tab[c.id] ?? 'stats') === t.key"
          :class="(tab[c.id] ?? 'stats') === t.key ? 'border-brand-600 text-brand-700' : 'border-transparent text-slate-500 hover:text-slate-800'"
          class="-mb-px shrink-0 border-b-2 px-3 py-2 text-sm font-medium" @click="tab[c.id] = t.key">
          {{ t.label }}
          <span v-if="t.key === 'homework' && pendingCount(c.id)" class="ml-1 rounded-full bg-rose-500 px-1.5 text-[11px] font-semibold text-white">{{ pendingCount(c.id) }}</span>
        </button>
      </div>

      <section v-if="(tab[c.id] ?? 'stats') === 'stats'" class="mt-3" data-part="stats">
        <ChildStatsPanel v-if="stats[c.id]" :stats="stats[c.id]" :has-robot="Boolean(c.robot)" />
      </section>

      <section v-else-if="tab[c.id] === 'questions'" class="mt-3" data-part="questions">
        <ul v-if="questions[c.id]?.length" class="space-y-3">
          <li v-for="(q, i) in questions[c.id]" :key="i" class="rounded-xl border border-slate-200 p-3 text-sm" data-question>
            <p class="flex flex-wrap items-center gap-x-2 text-xs text-slate-400">
              <span>{{ shortDateTime(q.asked_at) }}</span>
              <span class="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-600">
                {{ q.source === 'robot' ? 'Hỏi robot' : 'Hỏi bằng chữ' }}{{ MODE_LABEL[q.mode] ? ' · ' + MODE_LABEL[q.mode] : '' }}
              </span>
            </p>
            <p class="mt-1.5 flex gap-2">
              <MessageCircleQuestion class="mt-0.5 size-4 shrink-0 text-brand-600" />
              <span class="min-w-0 whitespace-pre-line break-words font-medium">{{ q.question }}</span>
            </p>
            <p class="mt-1.5 flex gap-2 rounded-lg bg-slate-50 px-2.5 py-2 text-slate-700">
              <Bot class="mt-0.5 size-4 shrink-0 text-slate-500" />
              <span class="min-w-0 whitespace-pre-line break-words">
                {{ q.status === 'ok' ? q.answer : 'Robot chưa trả lời được (mất kết nối AI).' }}
              </span>
            </p>
          </li>
        </ul>
        <p v-else class="text-sm text-slate-400">
          {{ c.robot ? 'Con chưa hỏi robot câu nào.' : 'Ghép robot để xem các câu con đã hỏi.' }}
        </p>
      </section>

      <section v-else-if="tab[c.id] === 'homework'" class="mt-3" data-part="homework">
        <ul v-if="homework[c.id]?.length" class="space-y-3">
          <li v-for="h in homework[c.id]" :key="h.id" :data-homework="h.title" :data-status="h.status"
            class="rounded-xl border border-slate-200 p-3">
            <div class="flex items-start justify-between gap-3">
              <div class="min-w-0">
                <p class="font-medium">{{ h.title }}</p>
                <p v-if="h.description" class="whitespace-pre-line break-words text-sm text-slate-600">{{ h.description }}</p>
                <a v-if="h.resource_url" :href="h.resource_url" target="_blank" rel="noopener noreferrer"
                  class="text-sm text-brand-600 underline">Mở tài liệu của bài</a>
                <p class="mt-0.5 text-xs text-slate-400">
                  Lớp {{ h.class_name }}
                  <template v-if="h.due_date"> · hạn
                    <span :class="isOverdue(h.due_date, h.status !== 'todo') ? 'font-semibold text-rose-600' : ''">{{ shortDate(h.due_date) }}{{ isOverdue(h.due_date, h.status !== 'todo') ? ' (quá hạn)' : '' }}</span>
                  </template>
                </p>
              </div>
              <span :class="STATUS[h.status].cls" class="shrink-0 rounded-md px-2 py-0.5 text-xs font-semibold">{{ STATUS[h.status].label }}</span>
            </div>

            <!-- Chưa nộp / đang sửa: gõ bài làm, có chữ mới bấm Nộp được -->
            <form v-if="showForm(c, h)" class="mt-2" @submit.prevent="submit(c, h)">
              <textarea v-model="drafts[hwKey(c, h)]" rows="3" maxlength="2000" :aria-label="`Bài làm của con: ${h.title}`"
                placeholder="Gõ lại bài làm của con, vd: 5 < 8, 9 > 4, 7 = 7 ..."
                class="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
              <div class="mt-1 flex flex-wrap items-center justify-between gap-2">
                <span class="text-xs text-slate-400">Chỉ nộp bằng chữ — hệ thống không nhận ảnh để bảo vệ dữ liệu của trẻ.</span>
                <div class="flex gap-2">
                  <button v-if="h.status !== 'todo'" type="button" class="rounded-lg border border-slate-200 px-3 py-1.5 text-sm" @click="editingHw = null">Hủy</button>
                  <button type="submit" :disabled="busy || !(drafts[hwKey(c, h)] ?? '').trim()"
                    class="rounded-lg bg-brand-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-50">
                    {{ h.status === 'todo' ? 'Nộp bài' : 'Nộp lại' }}
                  </button>
                </div>
              </div>
            </form>

            <!-- Đã nộp / đã nhận xét -->
            <template v-else>
              <div class="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-sm" data-part="answer">
                <p class="text-xs text-slate-400">Bài làm đã nộp{{ h.submitted_at ? ' lúc ' + shortDateTime(h.submitted_at) : '' }}</p>
                <p class="whitespace-pre-line break-words">{{ h.answer || '(không có nội dung)' }}</p>
              </div>
              <div v-if="h.status === 'reviewed'" class="mt-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm" data-part="feedback">
                <p class="text-xs text-emerald-700">Nhận xét của giáo viên{{ h.reviewed_at ? ' · ' + shortDateTime(h.reviewed_at) : '' }}</p>
                <p class="whitespace-pre-line break-words text-emerald-900">{{ h.feedback }}</p>
              </div>
              <div v-else class="mt-2 flex gap-2">
                <button :disabled="busy" class="rounded-lg border border-slate-200 px-3 py-1.5 text-sm hover:bg-slate-50" @click="editSubmission(c, h)">Sửa bài nộp</button>
                <button :disabled="busy" class="rounded-lg px-3 py-1.5 text-sm text-rose-600 hover:bg-rose-50" @click="withdraw(c, h)">Rút bài</button>
              </div>
            </template>
          </li>
        </ul>
        <p v-else class="text-sm text-slate-400">
          {{ c.classes.length ? 'Giáo viên chưa giao bài tập nào.' : 'Cho con vào lớp (nhập mã lớp ở trên) để nhận bài tập từ giáo viên.' }}
        </p>
      </section>

      <section v-else-if="tab[c.id] === 'elections'" class="mt-3">
        <ChildElections :student-id="c.id" :nickname="c.nickname" :has-class="c.classes.length > 0" />
      </section>

      <section v-else class="mt-3" data-part="activity">
        <ul v-if="activity[c.id]?.events.length" class="divide-y divide-slate-100 text-sm">
          <li v-for="e in activity[c.id].events" :key="e.id" class="flex flex-wrap gap-x-3 py-1.5">
            <span class="shrink-0 text-xs text-slate-400">{{ e.timestamp }}</span>
            <span class="font-medium">{{ e.category_name }}</span>
            <span class="min-w-0 break-words text-slate-500">{{ e.detail }}</span>
          </li>
        </ul>
        <p v-else class="text-sm text-slate-400">
          {{ c.robot ? 'Chưa có hoạt động nào từ robot.' : 'Ghép robot để xem hoạt động học của con.' }}
        </p>
      </section>
    </article>
  </div>
</template>
