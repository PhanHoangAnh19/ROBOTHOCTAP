<script setup lang="ts">
// Trang mở ra khi phụ huynh quét mã QR trên robot: /ghep-robot?ma=XXXXXXXX.
// Chọn con (hoặc thêm bé mới: biệt danh + khối lớp) rồi ghép. Sau khi ghép, robot tự nhận token từ backend
// (POST /api/v1/devices/claim), phụ huynh không phải nhập key nào.
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { Bot, CheckCircle2, Smartphone } from 'lucide-vue-next'
import { AdminApiError } from '@/api/admin'
import { createStudent, listStudents, pairRobot, type Student } from '@/api/family'

const route = useRoute()
const normalize = (v: string) => v.replace(/[^A-Za-z0-9]/g, '').toUpperCase().slice(0, 16)

const code = ref(normalize(typeof route.query.ma === 'string' ? route.query.ma : ''))
const children = ref<Student[]>([])
/** id của bé, hoặc 'new' để thêm bé mới */
const pick = ref<number | 'new'>('new')
const newChild = reactive({ nickname: '', grade: 1 })
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const done = ref<Student | null>(null)

const freeChildren = computed(() => children.value.filter((c) => !c.robot))
const ready = computed(
  () => !busy.value && code.value.length >= 4 && (pick.value !== 'new' || newChild.nickname.trim() !== ''),
)

async function load() {
  loading.value = true
  try {
    children.value = await listStudents()
    pick.value = freeChildren.value[0]?.id ?? 'new'
  } catch (err) {
    error.value = err instanceof AdminApiError ? err.message : 'Không kết nối được máy chủ'
  } finally {
    loading.value = false
  }
}

async function submit() {
  if (!ready.value) return
  busy.value = true
  error.value = ''
  try {
    const childId =
      pick.value === 'new' ? (await createStudent({ nickname: newChild.nickname.trim(), grade: newChild.grade })).id : pick.value
    done.value = await pairRobot(childId, code.value)
  } catch (err) {
    error.value = err instanceof AdminApiError ? err.message : 'Có lỗi xảy ra, thử lại sau'
    await load() // bé mới có thể đã được tạo dù ghép lỗi: tải lại để không tạo trùng
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="mx-auto max-w-lg p-4 sm:p-6 lg:p-8">
    <div class="flex items-center gap-3">
      <span class="grid size-11 place-items-center rounded-xl bg-brand-50 text-brand-600"><Bot class="size-6" /></span>
      <div>
        <h1 class="text-2xl font-bold tracking-tight">Ghép robot với con</h1>
        <p class="text-sm text-slate-500">Mã ghép lấy từ mã QR trên robot.</p>
      </div>
    </div>

    <!-- Ghép xong -->
    <section v-if="done" class="mt-6 rounded-2xl border border-emerald-200 bg-emerald-50 p-5" data-section="paired">
      <p class="flex items-center gap-2 font-semibold text-emerald-800">
        <CheckCircle2 class="size-5" />Đã ghép robot "{{ done.robot?.name }}" với bé {{ done.nickname }}
      </p>
      <p class="mt-2 text-sm text-emerald-800">
        Robot sẽ tự kết nối trong vài giây, không cần nhập mã nào thêm. Từ giờ cảnh báo tư thế và câu hỏi của bé sẽ hiện ở trang của con.
      </p>
      <RouterLink to="/con-cua-toi" class="mt-4 inline-block rounded-lg bg-brand-600 px-4 py-2 text-sm font-medium text-white hover:bg-brand-700">
        Xem trang của con
      </RouterLink>
      <p class="mt-4 flex gap-2 rounded-lg bg-white/70 px-3 py-2 text-xs text-slate-600">
        <Smartphone class="size-4 shrink-0" />
        <span>Mẹo: trong trình duyệt điện thoại, chọn <b>"Thêm vào màn hình chính"</b> để lần sau mở dashboard như một ứng dụng, không cần quét lại mã.</span>
      </p>
    </section>

    <form v-else class="mt-6 space-y-4 rounded-2xl border border-slate-200 bg-white p-5" @submit.prevent="submit">
      <label class="block">
        <span class="text-xs font-medium text-slate-500">Mã ghép robot</span>
        <input :value="code" maxlength="16" data-field="code" placeholder="vd: U9MQTYWQ" autocapitalize="characters"
          class="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2 font-mono text-lg tracking-widest outline-none placeholder:font-sans placeholder:text-sm placeholder:tracking-normal focus:border-brand-500"
          @input="code = normalize(($event.target as HTMLInputElement).value)" />
      </label>

      <fieldset v-if="!loading">
        <legend class="text-xs font-medium text-slate-500">Robot này dành cho</legend>
        <div class="mt-1.5 space-y-2">
          <label v-for="c in freeChildren" :key="c.id" :data-child="c.nickname"
            :class="pick === c.id ? 'border-brand-500 bg-brand-50' : 'border-slate-200'"
            class="flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm">
            <input v-model="pick" type="radio" name="child" :value="c.id" class="accent-brand-600" />
            Bé <b>{{ c.nickname }}</b> · lớp {{ c.grade }}
          </label>
          <label :class="pick === 'new' ? 'border-brand-500 bg-brand-50' : 'border-slate-200'"
            class="flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm" data-child="new">
            <input v-model="pick" type="radio" name="child" value="new" class="accent-brand-600" />
            Thêm bé mới
          </label>
        </div>
        <p v-if="children.length > freeChildren.length" class="mt-2 text-xs text-slate-400">
          Bé đã có robot không hiện ở đây; muốn đổi robot, bỏ ghép ở "Con của tôi" trước.
        </p>
      </fieldset>

      <div v-if="pick === 'new'" class="grid grid-cols-[1fr_auto] gap-3">
        <label class="block">
          <span class="text-xs font-medium text-slate-500">Biệt danh của bé (không cần tên thật)</span>
          <input v-model="newChild.nickname" maxlength="30" data-field="nickname" placeholder="vd: Bin"
            class="mt-1 block w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        </label>
        <label class="block">
          <span class="text-xs font-medium text-slate-500">Khối</span>
          <select v-model.number="newChild.grade" data-field="grade"
            class="mt-1 block rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500">
            <option v-for="g in 5" :key="g" :value="g">Lớp {{ g }}</option>
          </select>
        </label>
      </div>

      <p v-if="error" role="alert" class="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700">{{ error }}</p>

      <button type="submit" :disabled="!ready"
        class="w-full rounded-lg bg-brand-600 py-2.5 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50">
        {{ busy ? 'Đang ghép...' : 'Ghép robot' }}
      </button>
    </form>
  </div>
</template>
