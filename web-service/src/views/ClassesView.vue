<script setup lang="ts">
// Trang giáo viên: tạo lớp, gửi mã lớp cho phụ huynh, xem các bé đã vào lớp và hoạt động gần đây của lớp.
// Giáo viên chỉ thấy lớp của mình; admin xem được mọi lớp nhưng KHÔNG tạo / sửa / xóa (backend trả 403).
// Giáo viên giao bài tập cho cả lớp (chữ + link tài liệu, không ảnh), xem bài phụ huynh nộp và viết nhận xét.
import { computed, onMounted, reactive, ref } from 'vue'
import { ClipboardList, Copy, GraduationCap, Plus, RefreshCw, RotateCw, Trash2, UserMinus } from 'lucide-vue-next'
import { auth } from '@/stores/auth'
import { AdminApiError } from '@/api/admin'
import {
  classHomework, classStudents, createClass, createHomework, deleteClass, deleteHomework, isOverdue, leaveClass,
  listClasses, renewClassCode, reviewSubmission, shortDate, shortDateTime, studentEvents,
  type Homework, type SchoolClass, type Student, type StudentEvent, type Submission,
} from '@/api/family'

type Notice = { kind: 'ok' | 'error'; text: string } | null

const classes = ref<SchoolClass[]>([])
const selectedId = ref<number | null>(null)
const students = ref<Student[]>([])
const events = ref<StudentEvent[]>([])
const loading = ref(true)
const busy = ref(false)
const notice = ref<Notice>(null)
const newName = ref('')
const homework = ref<Homework[]>([])
const hwForm = reactive({ title: '', description: '', resource_url: '', due_date: '' })
/** Nhận xét đang gõ, theo khóa "bài-bé" */
const feedbackDraft = reactive<Record<string, string>>({})
/** Admin chỉ xem */
const readOnly = computed(() => auth.role === 'admin')

const selected = computed(() => classes.value.find((c) => c.id === selectedId.value) ?? null)
const classEvents = computed(() => {
  const ids = new Set(students.value.map((s) => s.id))
  return events.value.filter((e) => ids.has(e.student_id)).slice(0, 15)
})

const errorText = (err: unknown) => (err instanceof AdminApiError ? err.message : 'Có lỗi xảy ra, thử lại sau')

async function loadClass() {
  if (selectedId.value === null) {
    students.value = []
    homework.value = []
    return
  }
  const [list, ev, hw] = await Promise.all([
    classStudents(selectedId.value), studentEvents(undefined, 100), classHomework(selectedId.value),
  ])
  students.value = list
  events.value = ev.events
  homework.value = hw
}

async function load() {
  loading.value = true
  try {
    classes.value = await listClasses()
    if (!classes.value.some((c) => c.id === selectedId.value)) selectedId.value = classes.value[0]?.id ?? null
    await loadClass()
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

async function select(id: number) {
  selectedId.value = id
  try {
    await loadClass()
  } catch (err) {
    notice.value = { kind: 'error', text: errorText(err) }
  }
}

async function addClass() {
  const name = newName.value.trim()
  if (!name) return (notice.value = { kind: 'error', text: 'Nhập tên lớp, vd 3A' })
  busy.value = true
  notice.value = null
  try {
    const created = await createClass(name)
    selectedId.value = created.id
    await load()
    newName.value = ''
    notice.value = { kind: 'ok', text: `Đã tạo lớp ${name} — gửi mã ${created.join_code} cho phụ huynh` }
  } catch (err) {
    notice.value = { kind: 'error', text: errorText(err) }
  } finally {
    busy.value = false
  }
}

async function copyCode(c: SchoolClass) {
  try {
    await navigator.clipboard.writeText(c.join_code)
    notice.value = { kind: 'ok', text: `Đã sao chép mã lớp ${c.join_code}` }
  } catch {
    notice.value = { kind: 'error', text: 'Trình duyệt chặn sao chép — hãy chép tay mã lớp' }
  }
}

function renew(c: SchoolClass) {
  if (!confirm(`Đổi mã lớp ${c.name}? Mã cũ sẽ không dùng được nữa (các bé đã vào lớp vẫn ở lại).`)) return
  run(() => renewClassCode(c.id), `Đã đổi mã lớp ${c.name}`)
}

function removeClass(c: SchoolClass) {
  if (!confirm(`Xóa lớp ${c.name}? Các bé sẽ bị rút khỏi lớp (hồ sơ của bé vẫn còn ở phía phụ huynh).`)) return
  run(() => deleteClass(c.id), `Đã xóa lớp ${c.name}`)
}

function removeStudent(s: Student) {
  if (!selected.value || !confirm(`Xóa "${s.nickname}" khỏi lớp ${selected.value.name}?`)) return
  const className = selected.value.name
  run(() => leaveClass(s.id, selected.value!.id), `Đã xóa "${s.nickname}" khỏi lớp ${className}`)
}

async function addHomework() {
  if (!selected.value) return
  const title = hwForm.title.trim()
  if (!title) return (notice.value = { kind: 'error', text: 'Nhập tên bài tập' })
  const ok = await run(
    () =>
      createHomework(selected.value!.id, {
        title,
        description: hwForm.description.trim(),
        resource_url: hwForm.resource_url.trim() || null,
        due_date: hwForm.due_date || null,
      }),
    `Đã giao bài "${title}" cho lớp ${selected.value.name}`,
  )
  if (ok) Object.assign(hwForm, { title: '', description: '', resource_url: '', due_date: '' })
}

const fbKey = (h: Homework, sub: Submission) => `${h.id}-${sub.student_id}`

async function review(h: Homework, sub: Submission) {
  const key = fbKey(h, sub)
  const feedback = (feedbackDraft[key] ?? '').trim()
  if (!feedback) return (notice.value = { kind: 'error', text: 'Nhập nhận xét trước khi gửi' })
  if (await run(() => reviewSubmission(h.id, sub.student_id, feedback), `Đã nhận xét bài của "${sub.nickname}"`)) delete feedbackDraft[key]
}

function removeHomework(h: Homework) {
  if (!confirm(`Xóa bài tập "${h.title}"? Đánh dấu "đã xong" của phụ huynh cũng bị xóa.`)) return
  run(() => deleteHomework(h.id), `Đã xóa bài "${h.title}"`)
}

onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-5xl space-y-5 p-4 sm:p-6 lg:p-8">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-2xl font-bold tracking-tight">{{ readOnly ? 'Lớp học' : 'Lớp của tôi' }}</h1>
        <p v-if="readOnly" class="mt-1 text-sm text-slate-500" data-readonly-note>
          Chế độ xem của quản trị viên: xem được mọi lớp, học sinh và bài tập; chỉ giáo viên của lớp mới tạo, sửa, xóa.
        </p>
        <p v-else class="mt-1 text-sm text-slate-500">Tạo lớp rồi gửi <b>mã lớp</b> cho phụ huynh; phụ huynh nhập mã ở trang "Con của tôi" để con vào lớp.</p>
      </div>
      <button class="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Tải lại" @click="load"><RefreshCw class="size-4" /></button>
    </div>

    <form v-if="!readOnly" class="flex flex-wrap gap-2 rounded-2xl border border-slate-200 bg-white p-4" data-form="add-class" @submit.prevent="addClass">
      <input v-model="newName" maxlength="40" placeholder="Tên lớp, vd 3A" aria-label="Tên lớp mới"
        class="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500 sm:w-auto sm:flex-1" />
      <button type="submit" :disabled="busy"
        class="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60">
        <Plus class="size-4" /> Tạo lớp
      </button>
    </form>

    <p v-if="notice" role="status" data-notice="classes"
      :class="notice.kind === 'ok' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'"
      class="rounded-lg px-3 py-2 text-sm">{{ notice.text }}</p>

    <p v-if="loading && !classes.length" class="py-8 text-center text-sm text-slate-400">Đang tải...</p>
    <p v-else-if="!classes.length" class="rounded-2xl border border-dashed border-slate-300 py-10 text-center text-sm text-slate-500">
      {{ readOnly ? 'Chưa có giáo viên nào tạo lớp.' : 'Chưa có lớp nào. Tạo lớp ở ô phía trên.' }}
    </p>

    <div v-else class="grid gap-5 lg:grid-cols-[16rem_1fr]">
      <!-- Danh sách lớp -->
      <ul class="space-y-2">
        <li v-for="c in classes" :key="c.id">
          <button :data-class="c.name" @click="select(c.id)"
            :class="c.id === selectedId ? 'border-brand-500 bg-brand-50' : 'border-slate-200 bg-white hover:bg-slate-50'"
            class="flex w-full items-center justify-between gap-2 rounded-xl border px-4 py-3 text-left">
            <span class="flex items-center gap-2 font-medium"><GraduationCap class="size-4 text-brand-600" /> {{ c.name }}</span>
            <span class="text-xs text-slate-500">{{ c.student_count }} bé</span>
          </button>
        </li>
      </ul>

      <!-- Chi tiết lớp đang chọn -->
      <section v-if="selected" class="space-y-4 rounded-2xl border border-slate-200 bg-white p-5" data-section="class-detail">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 class="text-lg font-semibold">Lớp {{ selected.name }}</h2>
            <p class="text-xs text-slate-500">Giáo viên: {{ selected.teacher_username }}</p>
          </div>
          <button v-if="!readOnly" :disabled="busy" aria-label="Xóa lớp" class="rounded-lg p-1.5 text-rose-600 hover:bg-rose-50" @click="removeClass(selected)"><Trash2 class="size-4" /></button>
        </div>

        <div class="flex flex-wrap items-center gap-2 rounded-xl bg-slate-50 p-3">
          <span class="text-sm text-slate-600">Mã lớp</span>
          <span class="rounded-lg bg-white px-3 py-1 font-mono text-lg font-semibold tracking-[0.2em] ring-1 ring-slate-200" data-join-code>{{ selected.join_code }}</span>
          <button v-if="!readOnly" class="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-sm text-brand-700 hover:bg-brand-50" @click="copyCode(selected)"><Copy class="size-4" /> Sao chép</button>
          <button v-if="!readOnly" :disabled="busy" class="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-sm text-slate-600 hover:bg-slate-200" @click="renew(selected)"><RotateCw class="size-4" /> Đổi mã</button>
        </div>

        <div>
          <h3 class="text-sm font-medium">Học sinh ({{ students.length }})</h3>
          <ul v-if="students.length" class="mt-2 divide-y divide-slate-100">
            <li v-for="s in students" :key="s.id" :data-student="s.nickname" class="flex items-center justify-between gap-2 py-2 text-sm">
              <span><b>{{ s.nickname }}</b> <span class="text-slate-500">· lớp {{ s.grade }} · {{ s.robot ? 'có robot' : 'chưa ghép robot' }}</span></span>
              <button v-if="!readOnly" :disabled="busy" :aria-label="`Xóa ${s.nickname} khỏi lớp`" class="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600" @click="removeStudent(s)"><UserMinus class="size-4" /></button>
            </li>
          </ul>
          <p v-else class="mt-2 text-sm text-slate-400">Chưa có bé nào. Gửi mã lớp cho phụ huynh để con vào lớp.</p>
        </div>

        <div data-part="homework">
          <h3 class="flex items-center gap-1.5 text-sm font-medium"><ClipboardList class="size-4 text-brand-600" /> Bài tập ({{ homework.length }})</h3>
          <form v-if="!readOnly" class="mt-2 grid gap-2 sm:grid-cols-[1fr_auto]" data-form="add-homework" @submit.prevent="addHomework">
            <input v-model="hwForm.title" maxlength="80" placeholder="Tên bài, vd Toán trang 12 bài 1–3" aria-label="Tên bài tập"
              class="rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
            <input v-model="hwForm.due_date" type="date" aria-label="Hạn nộp"
              class="rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
            <textarea v-model="hwForm.description" maxlength="1000" rows="2" placeholder="Đề bài / hướng dẫn, vd: Điền dấu <, >, = vào chỗ chấm: 5 ... 8" aria-label="Mô tả bài tập"
              class="rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500 sm:col-span-2" />
            <input v-model="hwForm.resource_url" type="url" maxlength="300" placeholder="Link tài liệu (không bắt buộc), vd https://drive.google.com/..." aria-label="Link tài liệu"
              class="rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
            <button type="submit" :disabled="busy"
              class="inline-flex items-center justify-center gap-1.5 self-start rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700 disabled:opacity-60">
              <Plus class="size-4" /> Giao bài
            </button>
          </form>
          <p v-if="!readOnly" class="mt-1 text-xs text-slate-400">
            Đề bài và bài nộp chỉ bằng chữ (không ảnh, theo nguyên tắc bảo vệ dữ liệu trẻ em). Cần hình minh họa thì dán link tài liệu.
          </p>
          <ul v-if="homework.length" class="mt-2 space-y-3">
            <li v-for="h in homework" :key="h.id" :data-homework="h.title" class="rounded-xl border border-slate-200 p-3 text-sm">
              <div class="flex items-start gap-3">
                <div class="min-w-0 flex-1">
                  <p class="font-medium">{{ h.title }}</p>
                  <p v-if="h.description" class="whitespace-pre-line break-words text-slate-600">{{ h.description }}</p>
                  <a v-if="h.resource_url" :href="h.resource_url" target="_blank" rel="noopener noreferrer" class="text-brand-600 underline">Mở tài liệu</a>
                  <p class="mt-0.5 text-xs text-slate-400">
                    <template v-if="h.due_date">Hạn
                      <span :class="isOverdue(h.due_date) ? 'font-semibold text-rose-600' : ''">{{ shortDate(h.due_date) }}</span> ·
                    </template>
                    <span data-done-count>{{ h.submissions.length }}/{{ h.student_count }} bé đã nộp</span>
                  </p>
                </div>
                <button v-if="!readOnly" :disabled="busy" :aria-label="`Xóa bài ${h.title}`" class="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600" @click="removeHomework(h)"><Trash2 class="size-4" /></button>
              </div>

              <!-- Bài nộp của từng bé -->
              <ul v-if="h.submissions.length" class="mt-2 space-y-2 border-t border-slate-100 pt-2">
                <li v-for="sub in h.submissions" :key="sub.student_id" :data-submission="sub.nickname" class="rounded-lg bg-slate-50 px-3 py-2">
                  <p class="text-xs text-slate-500"><b class="text-slate-800">{{ sub.nickname }}</b> nộp lúc {{ shortDateTime(sub.submitted_at) }}</p>
                  <p class="whitespace-pre-line break-words">{{ sub.answer || '(không có nội dung)' }}</p>
                  <p v-if="sub.feedback" class="mt-1 rounded bg-emerald-50 px-2 py-1 text-emerald-800" data-part="feedback">Nhận xét: {{ sub.feedback }}</p>
                  <form v-else-if="!readOnly" class="mt-1.5 flex gap-2" @submit.prevent="review(h, sub)">
                    <input v-model="feedbackDraft[fbKey(h, sub)]" maxlength="500" :aria-label="`Nhận xét bài của ${sub.nickname}`" placeholder="Nhận xét, vd: Con làm đúng hết, giỏi lắm!"
                      class="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm outline-none focus:border-brand-500" />
                    <button type="submit" :disabled="busy || !(feedbackDraft[fbKey(h, sub)] ?? '').trim()"
                      class="rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50">Gửi</button>
                  </form>
                  <p v-else class="mt-1 text-xs text-slate-400">Chưa nhận xét</p>
                </li>
              </ul>
            </li>
          </ul>
          <p v-else class="mt-2 text-sm text-slate-400">Chưa giao bài tập nào.</p>
        </div>

        <div>
          <h3 class="text-sm font-medium">Hoạt động gần đây của lớp</h3>
          <ul v-if="classEvents.length" class="mt-2 divide-y divide-slate-100 text-sm">
            <li v-for="e in classEvents" :key="e.id" class="flex flex-wrap gap-x-3 py-1.5">
              <span class="shrink-0 text-xs text-slate-400">{{ e.timestamp }}</span>
              <span class="font-medium">{{ e.student_nickname }}</span>
              <span>{{ e.category_name }}</span>
              <span class="min-w-0 break-words text-slate-500">{{ e.detail }}</span>
            </li>
          </ul>
          <p v-else class="mt-2 text-sm text-slate-400">Chưa có hoạt động nào từ robot của các bé.</p>
        </div>
      </section>
    </div>
  </div>
</template>
