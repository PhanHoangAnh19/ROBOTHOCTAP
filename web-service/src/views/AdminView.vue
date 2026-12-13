<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { Bot, Check, Copy, KeyRound, Plus, RefreshCw, Server, ShieldCheck, Trash2, Wifi } from 'lucide-vue-next'
import {
  AdminApiError,
  createDevice,
  createProvider,
  deleteDevice,
  deleteProvider,
  issueDeviceToken,
  listDevices,
  listProviders,
  revokeDeviceToken,
  testProvider,
  updateDevice,
  updateProvider,
  type Device,
  type Provider,
} from '@/api/admin'

type Notice = { kind: 'ok' | 'error'; text: string } | null

const errorText = (err: unknown) => (err instanceof AdminApiError ? err.message : 'Có lỗi xảy ra, thử lại sau')

// ── Robot ───────────────────────────────────────────────────────────────────
const devices = ref<Device[]>([])
const deviceForm = reactive({ name: '', description: '' })
const deviceNotice = ref<Notice>(null)
const deviceBusy = ref(false)
/** Token vừa cấp: chỉ giữ trên màn hình này, rời trang là mất (backend chỉ lưu bản băm) */
const issued = ref<{ deviceName: string; token: string } | null>(null)
const copied = ref(false)

async function loadDevices() {
  try {
    devices.value = await listDevices()
  } catch (err) {
    deviceNotice.value = { kind: 'error', text: errorText(err) }
  }
}

async function runDevice(action: () => Promise<unknown>, okText: string) {
  deviceBusy.value = true
  deviceNotice.value = null
  try {
    await action()
    await loadDevices() // tải lại bảng trước rồi mới báo, để chữ "Đã xóa/Đã thêm" khớp với bảng
    deviceNotice.value = { kind: 'ok', text: okText }
  } catch (err) {
    deviceNotice.value = { kind: 'error', text: errorText(err) }
  } finally {
    deviceBusy.value = false
  }
}

function addDevice() {
  const name = deviceForm.name.trim()
  if (!name) {
    deviceNotice.value = { kind: 'error', text: 'Nhập tên robot' }
    return
  }
  runDevice(() => createDevice({ name, description: deviceForm.description.trim(), is_active: true }), `Đã thêm robot "${name}"`).then(() => {
    if (deviceNotice.value?.kind === 'ok') Object.assign(deviceForm, { name: '', description: '' })
  })
}

function toggleDevice(d: Device) {
  const next = !d.is_active
  runDevice(
    () => updateDevice(d.id, { name: d.name, description: d.description, is_active: next }),
    next ? `Đã bật robot "${d.name}"` : `Đã tắt robot "${d.name}" — token của robot này ngừng hoạt động`,
  )
}

async function issueToken(d: Device) {
  if (!confirm(`Cấp token mới cho "${d.name}"? Token cũ (nếu có) sẽ ngừng hoạt động ngay.`)) return
  deviceBusy.value = true
  deviceNotice.value = null
  copied.value = false
  try {
    const res = await issueDeviceToken(d.id)
    issued.value = { deviceName: d.name, token: res.token }
  } catch (err) {
    deviceNotice.value = { kind: 'error', text: errorText(err) }
  } finally {
    deviceBusy.value = false
  }
}

function revokeToken(d: Device) {
  if (!confirm(`Thu hồi token của "${d.name}"? Robot sẽ không gửi được sự kiện cho tới khi được cấp token mới.`)) return
  runDevice(() => revokeDeviceToken(d.id), `Đã thu hồi token của "${d.name}"`)
}

function removeDevice(d: Device) {
  if (!confirm(`Xóa robot "${d.name}"? Thao tác này không hoàn tác được.`)) return
  if (issued.value?.deviceName === d.name) issued.value = null
  runDevice(() => deleteDevice(d.id), `Đã xóa robot "${d.name}"`)
}

async function copyToken() {
  if (!issued.value) return
  try {
    await navigator.clipboard.writeText(issued.value.token)
    copied.value = true
  } catch {
    copied.value = false
  }
}

// ── Nhà cung cấp AI ─────────────────────────────────────────────────────────
const providers = ref<Provider[]>([])
const emptyProvider = { name: '', base_url: '', model: '', api_key: '', is_active: false }
const providerForm = reactive({ ...emptyProvider })
const editingId = ref<number | null>(null)
const providerNotice = ref<Notice>(null)
const providerBusy = ref(false)

async function loadProviders() {
  try {
    providers.value = await listProviders()
  } catch (err) {
    providerNotice.value = { kind: 'error', text: errorText(err) }
  }
}

function editProvider(p: Provider) {
  editingId.value = p.id
  Object.assign(providerForm, { name: p.name, base_url: p.base_url, model: p.model, api_key: '', is_active: p.is_active })
  providerNotice.value = { kind: 'ok', text: `Đang sửa "${p.name}" — nhập lại khóa API để lưu (khóa cũ không hiển thị vì lý do bảo mật)` }
}

function cancelEdit() {
  editingId.value = null
  Object.assign(providerForm, emptyProvider)
  providerNotice.value = null
}

async function saveProvider() {
  const data = { ...providerForm, name: providerForm.name.trim(), base_url: providerForm.base_url.trim(), model: providerForm.model.trim() }
  if (!data.name || !data.base_url || !data.model || !data.api_key) {
    providerNotice.value = { kind: 'error', text: 'Nhập đủ tên, URL, model và khóa API' }
    return
  }
  providerBusy.value = true
  providerNotice.value = null
  try {
    if (editingId.value === null) {
      await createProvider(data)
    } else {
      const old = providers.value.find((p) => p.id === editingId.value)
      await updateProvider(editingId.value, data, old?.config ?? {})
    }
    editingId.value = null
    Object.assign(providerForm, emptyProvider)
    await loadProviders()
    providerNotice.value = { kind: 'ok', text: `Đã lưu "${data.name}"` }
  } catch (err) {
    providerNotice.value = { kind: 'error', text: errorText(err) }
  } finally {
    providerForm.api_key = '' // không giữ khóa trên màn hình sau khi gửi
    providerBusy.value = false
  }
}

async function checkProvider(p: Provider) {
  providerBusy.value = true
  providerNotice.value = { kind: 'ok', text: `Đang kiểm tra "${p.name}"...` }
  try {
    await testProvider(p.id)
    providerNotice.value = { kind: 'ok', text: `"${p.name}" kết nối được` }
  } catch (err) {
    providerNotice.value = { kind: 'error', text: `"${p.name}": ${errorText(err)}` }
  } finally {
    providerBusy.value = false
  }
}

async function removeProvider(p: Provider) {
  if (!confirm(`Xóa nhà cung cấp "${p.name}"? Khóa API đã lưu sẽ bị xóa theo.`)) return
  providerBusy.value = true
  try {
    await deleteProvider(p.id)
    if (editingId.value === p.id) cancelEdit()
    await loadProviders()
    providerNotice.value = { kind: 'ok', text: `Đã xóa "${p.name}"` }
  } catch (err) {
    providerNotice.value = { kind: 'error', text: errorText(err) }
  } finally {
    providerBusy.value = false
  }
}

const fmtDate = (iso: string) => new Date(iso).toLocaleDateString('vi-VN')

onMounted(() => Promise.all([loadDevices(), loadProviders()]))
</script>

<template>
  <div class="mx-auto max-w-6xl space-y-6 p-4 sm:p-6 lg:p-8">
    <div>
      <h1 class="flex items-center gap-2 text-2xl font-bold tracking-tight"><ShieldCheck class="size-6 text-brand-600" /> Quản trị</h1>
      <p class="mt-1 text-sm text-slate-500">Chỉ quản trị viên thấy trang này · quản lý robot và nhà cung cấp AI</p>
    </div>

    <!-- ── Robot ── -->
    <section class="rounded-2xl border border-slate-200 bg-white p-5" data-section="devices">
      <div class="flex items-center justify-between gap-3">
        <h2 class="flex items-center gap-2 font-semibold"><Bot class="size-4 text-brand-600" /> Robot</h2>
        <button class="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Tải lại danh sách robot" @click="loadDevices"><RefreshCw class="size-4" /></button>
      </div>

      <form class="mt-4 flex flex-wrap gap-2" @submit.prevent="addDevice">
        <input v-model="deviceForm.name" placeholder="Tên robot (vd Robot bàn 1)" aria-label="Tên robot"
          class="min-w-40 flex-1 rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        <input v-model="deviceForm.description" placeholder="Mô tả (không bắt buộc)" aria-label="Mô tả robot"
          class="min-w-40 flex-1 rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        <button type="submit" :disabled="deviceBusy"
          class="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-brand-500 to-brand-700 px-3 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-60">
          <Plus class="size-4" /> Thêm robot
        </button>
      </form>

      <p v-if="deviceNotice" role="status" data-notice="devices"
        :class="deviceNotice.kind === 'ok' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'"
        class="mt-3 rounded-lg px-3 py-2 text-sm">{{ deviceNotice.text }}</p>

      <!-- Token vừa cấp: hiện đúng 1 lần -->
      <div v-if="issued" data-token-box class="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm">
        <p class="font-medium text-amber-800">Token của "{{ issued.deviceName }}" — chỉ hiện một lần, hãy sao chép và lưu vào robot ngay</p>
        <div class="mt-2 flex items-center gap-2">
          <code data-token class="min-w-0 flex-1 truncate rounded bg-white px-2 py-1.5 font-mono text-xs">{{ issued.token }}</code>
          <button class="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-white px-2.5 py-1.5 text-xs font-medium hover:bg-amber-100" @click="copyToken">
            <Check v-if="copied" class="size-3.5" /><Copy v-else class="size-3.5" /> {{ copied ? 'Đã chép' : 'Sao chép' }}
          </button>
          <button class="rounded-lg px-2 py-1.5 text-xs text-amber-800 hover:bg-amber-100" @click="issued = null">Ẩn</button>
        </div>
      </div>

      <div class="mt-4 overflow-x-auto">
        <table class="w-full text-sm">
          <thead class="text-left text-xs uppercase tracking-wide text-slate-500">
            <tr><th class="py-2 pr-3">Tên</th><th class="py-2 pr-3">Mô tả</th><th class="py-2 pr-3">Trạng thái</th><th class="py-2 pr-3">Ngày tạo</th><th class="py-2 text-right">Thao tác</th></tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="d in devices" :key="d.id" :data-device="d.name">
              <td class="py-2.5 pr-3 font-medium">{{ d.name }}</td>
              <td class="py-2.5 pr-3 text-slate-500">{{ d.description || '—' }}</td>
              <td class="py-2.5 pr-3">
                <button :disabled="deviceBusy" :aria-label="d.is_active ? 'Tắt robot' : 'Bật robot'" @click="toggleDevice(d)"
                  :class="d.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'"
                  class="rounded-full px-2.5 py-0.5 text-xs font-medium hover:opacity-80">{{ d.is_active ? 'Đang bật' : 'Đã tắt' }}</button>
              </td>
              <td class="py-2.5 pr-3 text-slate-500">{{ fmtDate(d.created_at) }}</td>
              <td class="py-2.5 text-right whitespace-nowrap">
                <button :disabled="deviceBusy" class="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-brand-700 hover:bg-brand-50" @click="issueToken(d)"><KeyRound class="size-3.5" /> Cấp token</button>
                <button :disabled="deviceBusy" class="rounded-lg px-2 py-1 text-xs text-slate-600 hover:bg-slate-100" @click="revokeToken(d)">Thu hồi token</button>
                <button :disabled="deviceBusy" aria-label="Xóa robot" class="rounded-lg p-1 text-rose-600 hover:bg-rose-50" @click="removeDevice(d)"><Trash2 class="size-4" /></button>
              </td>
            </tr>
            <tr v-if="!devices.length"><td colspan="5" class="py-6 text-center text-slate-400">Chưa có robot nào</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ── Nhà cung cấp AI ── -->
    <section class="rounded-2xl border border-slate-200 bg-white p-5" data-section="providers">
      <div class="flex items-center justify-between gap-3">
        <h2 class="flex items-center gap-2 font-semibold"><Server class="size-4 text-brand-600" /> Nhà cung cấp AI</h2>
        <button class="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Tải lại danh sách nhà cung cấp" @click="loadProviders"><RefreshCw class="size-4" /></button>
      </div>
      <p class="mt-1 text-xs text-slate-500">
        Chuẩn OpenAI-compatible (URL kết thúc bằng /v1). Chỉ bật được 1 nhà cung cấp cùng lúc; khi không có nhà cung cấp nào bật,
        backend dùng Gemini trong file .env. Khóa API được mã hóa và không bao giờ hiển thị lại.
      </p>

      <form class="mt-4 grid gap-2 sm:grid-cols-2" @submit.prevent="saveProvider">
        <input v-model="providerForm.name" placeholder="Tên (vd OpenRouter)" aria-label="Tên nhà cung cấp"
          class="rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        <input v-model="providerForm.model" placeholder="Model (vd gpt-4o-mini)" aria-label="Model"
          class="rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        <input v-model="providerForm.base_url" placeholder="URL (vd https://api.openai.com/v1)" aria-label="URL nhà cung cấp"
          class="rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        <input v-model="providerForm.api_key" type="password" autocomplete="new-password" aria-label="Khóa API"
          :placeholder="editingId === null ? 'Khóa API' : 'Nhập lại khóa API để lưu'"
          class="rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        <label class="flex items-center gap-2 text-sm text-slate-600">
          <input v-model="providerForm.is_active" type="checkbox" class="size-4 accent-brand-600" /> Bật làm nhà cung cấp đang dùng
        </label>
        <div class="flex justify-end gap-2">
          <button v-if="editingId !== null" type="button" class="rounded-lg px-3 py-2 text-sm text-slate-600 hover:bg-slate-100" @click="cancelEdit">Hủy</button>
          <button type="submit" :disabled="providerBusy"
            class="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-brand-500 to-brand-700 px-3 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-60">
            <Plus v-if="editingId === null" class="size-4" />{{ editingId === null ? 'Thêm nhà cung cấp' : 'Lưu thay đổi' }}
          </button>
        </div>
      </form>

      <p v-if="providerNotice" role="status" data-notice="providers"
        :class="providerNotice.kind === 'ok' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'"
        class="mt-3 rounded-lg px-3 py-2 text-sm">{{ providerNotice.text }}</p>

      <div class="mt-4 overflow-x-auto">
        <table class="w-full text-sm">
          <thead class="text-left text-xs uppercase tracking-wide text-slate-500">
            <tr><th class="py-2 pr-3">Tên</th><th class="py-2 pr-3">Model</th><th class="py-2 pr-3">URL</th><th class="py-2 pr-3">Trạng thái</th><th class="py-2 text-right">Thao tác</th></tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="p in providers" :key="p.id" :data-provider="p.name">
              <td class="py-2.5 pr-3 font-medium">{{ p.name }}</td>
              <td class="py-2.5 pr-3 font-mono text-xs">{{ p.model }}</td>
              <td class="max-w-56 truncate py-2.5 pr-3 text-slate-500">{{ p.base_url }}</td>
              <td class="py-2.5 pr-3">
                <span :class="p.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'" class="rounded-full px-2.5 py-0.5 text-xs font-medium">
                  {{ p.is_active ? 'Đang dùng' : 'Không dùng' }}
                </span>
              </td>
              <td class="py-2.5 text-right whitespace-nowrap">
                <button :disabled="providerBusy" class="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-brand-700 hover:bg-brand-50" @click="checkProvider(p)"><Wifi class="size-3.5" /> Kiểm tra</button>
                <button :disabled="providerBusy" class="rounded-lg px-2 py-1 text-xs text-slate-600 hover:bg-slate-100" @click="editProvider(p)">Sửa</button>
                <button :disabled="providerBusy" aria-label="Xóa nhà cung cấp" class="rounded-lg p-1 text-rose-600 hover:bg-rose-50" @click="removeProvider(p)"><Trash2 class="size-4" /></button>
              </td>
            </tr>
            <tr v-if="!providers.length"><td colspan="5" class="py-6 text-center text-slate-400">Chưa có nhà cung cấp nào — robot đang dùng Gemini trong file .env</td></tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>
