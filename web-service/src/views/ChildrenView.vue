<script setup lang="ts">
// Trang phụ huynh: tạo hồ sơ con (biệt danh + khối lớp), ghép robot bằng mã ghép, vào lớp bằng mã lớp của giáo viên;
// mỗi bé có 3 tab: thống kê cảnh báo 7 ngày, bài tập giáo viên giao (đánh dấu đã xong), hoạt động gần đây.
// Phụ huynh chỉ thấy con của mình (backend lọc theo tài khoản).
import { onMounted, reactive, ref } from 'vue'
import { Bot, GraduationCap, Pencil, Plus, RefreshCw, Trash2, X } from 'lucide-vue-next'
import ChildStatsPanel from '@/components/ChildStatsPanel.vue'
import { AdminApiError } from '@/api/admin'
import {
  childHomework, childStats, createStudent, deleteStudent, isOverdue, joinClass, leaveClass, listStudents, markHomework,
  pairRobot, shortDate, studentEvents, unpairRobot, updateStudent,
  type ChildHomework, type ChildStats, type Student, type StudentEvents,
} from '@/api/family'

type Tab = 'stats' | 'homework' | 'activity'
const TABS: { key: Tab; label: string }[] = [
  { key: 'stats', label: 'Thống kê cảnh báo' },
  { key: 'homework', label: 'Bài tập' },
  { key: 'activity', label: 'Hoạt động' },
]

type Notice = { kind: 'ok' | 'error'; text: string } | null

const children = ref<Student[]>([])
const activity = ref<Record<number, StudentEvents>>({})
const stats = ref<Record<number, ChildStats>>({})
const homework = ref<Record<number, ChildHomework[]>>({})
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
      children.value.map((c) => Promise.all([studentEvents(c.id, 10), childStats(c.id), childHomework(c.id)])),
    )
    activity.value = Object.fromEntries(children.value.map((c, i) => [c.id, results[i][0]]))
    stats.value = Object.fromEntries(children.value.map((c, i) => [c.id, results[i][1]]))
    homework.value = Object.fromEntries(children.value.map((c, i) => [c.id, results[i][2]]))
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

const pendingCount = (id: number) => (homework.value[id] ?? []).filter((h) => !h.done).length

async function toggleDone(c: Student, h: ChildHomework) {
  const done = !h.done
  await run(() => markHomework(c.id, h.id, done), done ? `Đã đánh dấu "${h.title}" là con đã làm xong` : `Đã bỏ đánh dấu "${h.title}"`)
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

      <section v-else-if="tab[c.id] === 'homework'" class="mt-3" data-part="homework">
        <ul v-if="homework[c.id]?.length" class="divide-y divide-slate-100">
          <li v-for="h in homework[c.id]" :key="h.id" :data-homework="h.title" class="flex items-start gap-3 py-2.5">
            <input type="checkbox" :checked="h.done" :disabled="busy" :aria-label="`Con đã làm xong: ${h.title}`"
              class="mt-1 size-4 shrink-0 accent-emerald-600" @change="toggleDone(c, h)" />
            <div class="min-w-0 flex-1">
              <p :class="h.done ? 'text-slate-400 line-through' : 'font-medium'">{{ h.title }}</p>
              <p v-if="h.description" class="break-words text-sm text-slate-500">{{ h.description }}</p>
              <p class="mt-0.5 text-xs text-slate-400">
                Lớp {{ h.class_name }}
                <template v-if="h.due_date"> · hạn
                  <span :class="isOverdue(h.due_date, h.done) ? 'font-semibold text-rose-600' : ''">{{ shortDate(h.due_date) }}{{ isOverdue(h.due_date, h.done) ? ' (quá hạn)' : '' }}</span>
                </template>
              </p>
            </div>
            <span :class="h.done ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'"
              class="shrink-0 rounded-md px-2 py-0.5 text-xs font-semibold">{{ h.done ? 'Đã xong' : 'Chưa xong' }}</span>
          </li>
        </ul>
        <p v-else class="text-sm text-slate-400">
          {{ c.classes.length ? 'Giáo viên chưa giao bài tập nào.' : 'Cho con vào lớp (nhập mã lớp ở trên) để nhận bài tập từ giáo viên.' }}
        </p>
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
