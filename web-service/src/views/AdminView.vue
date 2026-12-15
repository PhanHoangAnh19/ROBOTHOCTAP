<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref } from 'vue'
import { Bot, Check, Copy, GraduationCap, KeyRound, Link2, Plus, QrCode, RefreshCw, Server, ShieldCheck, Trash2, UserPlus, Users, Wifi } from 'lucide-vue-next'
import RobotQrDialog from '@/components/RobotQrDialog.vue'
import { isLocalOnly, publicBaseUrl } from '@/api/publicUrl'
import { ROLE_LABEL, type Role } from '@/api/auth'
import { auth } from '@/stores/auth'
import {
  AdminApiError,
  createAccount,
  createInvite,
  deleteInvite,
  listInvites,
  type Invite,
  listAccounts,
  updateAccount,
  type Account,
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

// ── Tài khoản: admin tạo trực tiếp (phụ huynh tự đăng ký được; giáo viên dùng link mời bên dưới) ──
const ROLES: Role[] = ['giao_vien', 'phu_huynh', 'admin']
const accounts = ref<Account[]>([])
const accountForm = reactive({ username: '', password: '', role: 'phu_huynh' as Role })
const accountNotice = ref<Notice>(null)
const accountBusy = ref(false)

async function loadAccounts() {
  try {
    accounts.value = await listAccounts()
  } catch (err) {
    accountNotice.value = { kind: 'error', text: errorText(err) }
  }
}

async function addAccount() {
  const username = accountForm.username.trim()
  if (!/^[A-Za-z0-9_.-]{3,40}$/.test(username)) {
    accountNotice.value = { kind: 'error', text: 'Tên đăng nhập 3–40 ký tự, chỉ gồm chữ không dấu, số, dấu . _ -' }
    return
  }
  if (accountForm.password.length < 8) {
    accountNotice.value = { kind: 'error', text: 'Mật khẩu phải có ít nhất 8 ký tự' }
    return
  }
  accountBusy.value = true
  accountNotice.value = null
  try {
    await createAccount({ username, password: accountForm.password, role: accountForm.role })
    await loadAccounts()
    accountNotice.value = { kind: 'ok', text: `Đã tạo tài khoản "${username}" (${ROLE_LABEL[accountForm.role]}). Gửi mật khẩu cho người dùng qua kênh riêng.` }
    Object.assign(accountForm, { username: '', role: 'phu_huynh' })
  } catch (err) {
    accountNotice.value = { kind: 'error', text: errorText(err) }
  } finally {
    accountForm.password = '' // không giữ mật khẩu trên màn hình
    accountBusy.value = false
  }
}

async function saveAccount(a: Account, change: Partial<Pick<Account, 'role' | 'is_active'>>, okText: string) {
  accountBusy.value = true
  accountNotice.value = null
  try {
    await updateAccount(a.id, { role: change.role ?? a.role, is_active: change.is_active ?? a.is_active })
    await loadAccounts()
    accountNotice.value = { kind: 'ok', text: okText }
  } catch (err) {
    await loadAccounts() // trả ô chọn vai trò về giá trị thật nếu bị từ chối
    accountNotice.value = { kind: 'error', text: errorText(err) }
  } finally {
    accountBusy.value = false
  }
}

function changeRole(a: Account, event: Event) {
  const role = (event.target as HTMLSelectElement).value as Role
  if (role !== a.role) saveAccount(a, { role }, `Đã đổi "${a.username}" thành ${ROLE_LABEL[role]}`)
}

function toggleAccount(a: Account) {
  if (a.is_active && !confirm(`Khóa tài khoản "${a.username}"? Người này bị đăng xuất ngay và không đăng nhập được nữa.`)) return
  saveAccount(a, { is_active: !a.is_active }, a.is_active ? `Đã khóa "${a.username}"` : `Đã mở khóa "${a.username}"`)
}

// ── Robot ───────────────────────────────────────────────────────────────────
const devices = ref<Device[]>([])
/** Robot đang mở hộp thoại mã QR ghép */
const qrDevice = ref<Device | null>(null)
const deviceForm = reactive({ name: '', description: '' })
const deviceNotice = ref<Notice>(null)
const deviceBusy = ref(false)
/** Token vừa cấp: chỉ giữ trên màn hình này, rời trang là mất (backend chỉ lưu bản băm) */
const issued = ref<{ deviceName: string; token: string } | null>(null)
const copied = ref(false)

/** Robot gọi API trong 2 phút gần nhất = đang chạy (robot gửi nhịp tim mỗi 60 giây) */
const LIVE_MS = 2 * 60 * 1000
const now = ref(Date.now())
const isLive = (d: Device) => !!d.last_seen_at && d.is_active && d.has_token && now.value - new Date(d.last_seen_at).getTime() < LIVE_MS
function seenText(d: Device) {
  if (!d.has_token) return 'Chưa cấp token'
  if (!d.last_seen_at) return 'Có token · chưa dùng lần nào'
  if (isLive(d)) return 'Đang dùng'
  return 'Có token · lần cuối ' + new Date(d.last_seen_at).toLocaleString('vi-VN', { dateStyle: 'short', timeStyle: 'short' })
}
let liveTimer: ReturnType<typeof setInterval> | undefined

async function loadDevices() {
  try {
    devices.value = await listDevices()
    now.value = Date.now()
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

/** Đang tải lần đầu: hiện "Đang tải..." thay vì "Chưa có ..." để không gây hiểu nhầm */
const loading = ref(true)
// ── Mời giáo viên: link dùng một lần, có hạn; giáo viên tự đặt tên + mật khẩu ──
const INVITE_STATUS = { active: 'Chưa dùng', used: 'Đã dùng', expired: 'Hết hạn' } as const
const invites = ref<Invite[]>([])
const inviteForm = reactive({ note: '', days: 7 })
const inviteNotice = ref<Notice>(null)
const inviteBusy = ref(false)
/** Link vừa tạo: chỉ hiện một lần (server không lưu mã rõ) */
const newInviteLink = ref('')
const inviteCopied = ref(false)

const fmtDateTime = (iso: string) => new Date(iso).toLocaleString('vi-VN', { dateStyle: 'short', timeStyle: 'short' })

async function loadInvites() {
  try {
    invites.value = await listInvites()
  } catch (err) {
    inviteNotice.value = { kind: 'error', text: errorText(err) }
  }
}

async function addInvite() {
  inviteBusy.value = true
  inviteNotice.value = null
  inviteCopied.value = false
  try {
    const created = await createInvite(inviteForm.note.trim(), inviteForm.days)
    newInviteLink.value = `${publicBaseUrl()}/dang-ky?moi=${encodeURIComponent(created.code)}`
    inviteForm.note = ''
    await loadInvites()
  } catch (err) {
    inviteNotice.value = { kind: 'error', text: errorText(err) }
  } finally {
    inviteBusy.value = false
  }
}

async function copyInvite() {
  try {
    await navigator.clipboard.writeText(newInviteLink.value)
    inviteCopied.value = true
  } catch {
    inviteNotice.value = { kind: 'error', text: 'Trình duyệt không cho sao chép, hãy bôi đen link rồi chép tay' }
  }
}

async function removeInvite(i: Invite) {
  const what = i.status === 'active' ? 'Hủy link mời này? Ai đang giữ link sẽ không dùng được nữa.' : 'Xóa dòng này khỏi danh sách?'
  if (!confirm(what)) return
  inviteBusy.value = true
  try {
    await deleteInvite(i.id)
    await loadInvites()
  } catch (err) {
    inviteNotice.value = { kind: 'error', text: errorText(err) }
  } finally {
    inviteBusy.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadAccounts(), loadInvites(), loadDevices(), loadProviders()])
  loading.value = false
  // Cập nhật robot nào đang chạy mỗi 30 giây
  liveTimer = setInterval(loadDevices, 30_000)
})
onUnmounted(() => clearInterval(liveTimer))
</script>

<template>
  <div class="mx-auto max-w-6xl space-y-6 p-4 sm:p-6 lg:p-8">
    <div>
      <h1 class="flex items-center gap-2 text-2xl font-bold tracking-tight"><ShieldCheck class="size-6 text-brand-600" /> Quản trị</h1>
      <p class="mt-1 text-sm text-slate-500">Chỉ quản trị viên thấy trang này · quản lý tài khoản, robot và nhà cung cấp AI</p>
    </div>

    <!-- ── Tài khoản ── -->
    <section class="rounded-2xl border border-slate-200 bg-white p-5" data-section="accounts">
      <div class="flex items-center justify-between gap-3">
        <h2 class="flex items-center gap-2 font-semibold"><Users class="size-4 text-brand-600" /> Tài khoản</h2>
        <button class="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Tải lại danh sách tài khoản" @click="loadAccounts"><RefreshCw class="size-4" /></button>
      </div>
      <p class="mt-1 text-xs text-slate-500">
        Tạo tài khoản trực tiếp cho bất kỳ vai trò nào. Phụ huynh cũng tự đăng ký được ở trang đăng nhập;
        giáo viên nên dùng "Mời giáo viên" bên dưới để tự đặt mật khẩu. Khóa tài khoản sẽ đăng xuất người đó ngay lập tức.
      </p>

      <form class="mt-4 flex flex-wrap gap-2" @submit.prevent="addAccount">
        <input v-model="accountForm.username" placeholder="Tên đăng nhập, vd co_lan" aria-label="Tên đăng nhập mới" autocomplete="off"
          class="w-full rounded-lg sm:w-auto sm:min-w-36 sm:flex-1 border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        <input v-model="accountForm.password" type="password" placeholder="Mật khẩu (≥ 8 ký tự)" aria-label="Mật khẩu mới" autocomplete="new-password"
          class="w-full rounded-lg sm:w-auto sm:min-w-36 sm:flex-1 border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        <select v-model="accountForm.role" aria-label="Vai trò tài khoản mới"
          class="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500">
          <option v-for="r in ROLES" :key="r" :value="r">{{ ROLE_LABEL[r] }}</option>
        </select>
        <button type="submit" :disabled="accountBusy"
          class="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-brand-500 to-brand-700 px-3 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-60">
          <UserPlus class="size-4" /> Tạo tài khoản
        </button>
      </form>

      <p v-if="accountNotice" role="status" data-notice="accounts"
        :class="accountNotice.kind === 'ok' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'"
        class="mt-3 rounded-lg px-3 py-2 text-sm">{{ accountNotice.text }}</p>

      <div class="mt-4 hidden overflow-x-auto sm:block">
        <table class="w-full text-sm">
          <thead class="text-left text-xs uppercase tracking-wide text-slate-500">
            <tr><th class="py-2 pr-3">Tên đăng nhập</th><th class="py-2 pr-3">Vai trò</th><th class="py-2 pr-3">Trạng thái</th><th class="py-2 text-right">Thao tác</th></tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="a in accounts" :key="a.id" :data-account="a.username">
              <td class="py-2.5 pr-3 font-medium">
                {{ a.username }}
                <span v-if="a.username === auth.username" class="ml-1 rounded bg-brand-50 px-1.5 py-0.5 text-[11px] font-medium text-brand-700">bạn</span>
              </td>
              <td class="py-2.5 pr-3">
                <select :value="a.role" :disabled="accountBusy || a.username === auth.username" :aria-label="`Vai trò của ${a.username}`"
                  class="rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs outline-none focus:border-brand-500 disabled:bg-slate-50"
                  @change="changeRole(a, $event)">
                  <option v-for="r in ROLES" :key="r" :value="r">{{ ROLE_LABEL[r] }}</option>
                </select>
              </td>
              <td class="py-2.5 pr-3">
                <span :class="a.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'" class="rounded-full px-2.5 py-0.5 text-xs font-medium">
                  {{ a.is_active ? 'Hoạt động' : 'Đã khóa' }}
                </span>
              </td>
              <td class="py-2.5 text-right">
                <button v-if="a.username !== auth.username" :disabled="accountBusy" @click="toggleAccount(a)"
                  :class="a.is_active ? 'text-rose-600 hover:bg-rose-50' : 'text-emerald-700 hover:bg-emerald-50'"
                  class="rounded-lg px-2 py-1 text-xs font-medium">{{ a.is_active ? 'Khóa' : 'Mở khóa' }}</button>
              </td>
            </tr>
            <tr v-if="!accounts.length"><td colspan="4" class="py-6 text-center text-slate-400">{{ loading ? 'Đang tải...' : 'Chưa có tài khoản nào' }}</td></tr>
          </tbody>
        </table>
      </div>
      <!-- Điện thoại: mỗi tài khoản một thẻ -->
      <ul class="mt-4 space-y-2 sm:hidden" data-mobile-list="accounts">
        <li v-for="a in accounts" :key="a.id" class="rounded-xl border border-slate-200 p-3">
          <div class="flex items-center justify-between gap-2">
            <p class="min-w-0 truncate font-medium">
              {{ a.username }}
              <span v-if="a.username === auth.username" class="ml-1 rounded bg-brand-50 px-1.5 py-0.5 text-[11px] font-medium text-brand-700">bạn</span>
            </p>
            <span :class="a.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'" class="shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium">
              {{ a.is_active ? 'Hoạt động' : 'Đã khóa' }}
            </span>
          </div>
          <div class="mt-2 flex items-center gap-2">
            <select :value="a.role" :disabled="accountBusy || a.username === auth.username" :aria-label="`Vai trò của ${a.username}`"
              class="flex-1 rounded-lg border border-slate-200 bg-white px-2 py-1.5 text-sm outline-none focus:border-brand-500 disabled:bg-slate-50"
              @change="changeRole(a, $event)">
              <option v-for="r in ROLES" :key="r" :value="r">{{ ROLE_LABEL[r] }}</option>
            </select>
            <button v-if="a.username !== auth.username" :disabled="accountBusy" @click="toggleAccount(a)"
              :class="a.is_active ? 'border-rose-200 text-rose-600' : 'border-emerald-200 text-emerald-700'"
              class="rounded-lg border px-3 py-1.5 text-sm font-medium">{{ a.is_active ? 'Khóa' : 'Mở khóa' }}</button>
          </div>
        </li>
        <li v-if="!accounts.length" class="py-6 text-center text-sm text-slate-400">{{ loading ? 'Đang tải...' : 'Chưa có tài khoản nào' }}</li>
      </ul>
    </section>

    <!-- ── Mời giáo viên ── -->
    <section class="rounded-2xl border border-slate-200 bg-white p-5" data-section="invites">
      <div class="flex items-center justify-between gap-3">
        <h2 class="flex items-center gap-2 font-semibold"><GraduationCap class="size-4 text-brand-600" /> Mời giáo viên</h2>
        <button class="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Tải lại danh sách link mời" @click="loadInvites"><RefreshCw class="size-4" /></button>
      </div>
      <p class="mt-1 text-xs text-slate-500">
        Tạo link mời rồi gửi cho giáo viên qua Zalo / email. Giáo viên mở link, tự đặt tên đăng nhập và mật khẩu, tài khoản tạo ra là
        <b>Giáo viên</b>. Mỗi link dùng được một lần và tự hết hạn; bạn không cần biết mật khẩu của giáo viên.
      </p>

      <form class="mt-4 flex flex-wrap gap-2" @submit.prevent="addInvite">
        <input v-model="inviteForm.note" maxlength="60" placeholder="Ghi chú (không bắt buộc), vd Cô Lan lớp 2A" aria-label="Ghi chú link mời"
          class="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500 sm:w-auto sm:min-w-48 sm:flex-1" />
        <select v-model.number="inviteForm.days" aria-label="Hạn dùng link mời"
          class="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-brand-500">
          <option :value="1">Hết hạn sau 1 ngày</option>
          <option :value="3">Hết hạn sau 3 ngày</option>
          <option :value="7">Hết hạn sau 7 ngày</option>
          <option :value="30">Hết hạn sau 30 ngày</option>
        </select>
        <button type="submit" :disabled="inviteBusy"
          class="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-brand-500 to-brand-700 px-3 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-60">
          <Link2 class="size-4" /> Tạo link mời
        </button>
      </form>

      <div v-if="newInviteLink" class="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3" data-part="new-invite">
        <p class="text-sm font-medium text-amber-900">Link mời chỉ hiện một lần: sao chép và gửi cho giáo viên ngay</p>
        <div class="mt-2 flex flex-wrap items-center gap-2">
          <code class="min-w-0 flex-1 break-all rounded-lg bg-white px-3 py-2 text-xs" data-part="invite-link">{{ newInviteLink }}</code>
          <button class="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-white px-3 py-1.5 text-sm font-medium text-amber-900" @click="copyInvite">
            <Check v-if="inviteCopied" class="size-4" /><Copy v-else class="size-4" /> {{ inviteCopied ? 'Đã chép' : 'Sao chép' }}
          </button>
          <button class="rounded-lg px-2 py-1.5 text-sm text-amber-900 hover:bg-amber-100" @click="newInviteLink = ''">Ẩn</button>
        </div>
        <p v-if="isLocalOnly(newInviteLink)" class="mt-2 text-xs text-amber-800">
          Link đang trỏ tới chính máy này nên máy khác không mở được. Kiểm tra máy đã nối Wi-Fi chưa.
        </p>
      </div>

      <p v-if="inviteNotice" role="status" data-notice="invites"
        :class="inviteNotice.kind === 'ok' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'"
        class="mt-3 rounded-lg px-3 py-2 text-sm">{{ inviteNotice.text }}</p>

      <ul v-if="invites.length" class="mt-4 divide-y divide-slate-100 text-sm">
        <li v-for="i in invites" :key="i.id" :data-invite="i.note || i.id" class="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
          <span :class="{ active: 'bg-amber-50 text-amber-700', used: 'bg-emerald-50 text-emerald-700', expired: 'bg-slate-100 text-slate-500' }[i.status]"
            class="rounded-full px-2.5 py-0.5 text-xs font-medium" data-part="status">{{ INVITE_STATUS[i.status] }}</span>
          <span class="min-w-0 flex-1 break-words">
            <b v-if="i.note">{{ i.note }}</b><span v-else class="text-slate-400">(không ghi chú)</span>
            <span class="text-xs text-slate-500">
              · tạo {{ fmtDateTime(i.created_at) }}
              <template v-if="i.status === 'used'"> · <b>{{ i.used_by_username }}</b> đã dùng lúc {{ fmtDateTime(i.used_at!) }}</template>
              <template v-else> · hạn {{ fmtDateTime(i.expires_at) }}</template>
            </span>
          </span>
          <button :disabled="inviteBusy" :aria-label="i.status === 'active' ? 'Hủy link mời' : 'Xóa khỏi danh sách'"
            class="rounded-lg p-1 text-rose-600 hover:bg-rose-50" @click="removeInvite(i)"><Trash2 class="size-4" /></button>
        </li>
      </ul>
      <p v-else class="mt-4 text-sm text-slate-400">Chưa tạo link mời nào.</p>
    </section>

    <!-- ── Robot ── -->
    <section class="rounded-2xl border border-slate-200 bg-white p-5" data-section="devices">
      <div class="flex items-center justify-between gap-3">
        <h2 class="flex items-center gap-2 font-semibold"><Bot class="size-4 text-brand-600" /> Robot</h2>
        <button class="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100" aria-label="Tải lại danh sách robot" @click="loadDevices"><RefreshCw class="size-4" /></button>
      </div>
      <p class="mt-1 text-xs text-slate-500">
        Dán nhãn <b>mã ghép</b> lên robot khi giao cho gia đình: phụ huynh nhập mã này ở trang "Con của tôi" để ghép robot với con.
        Robot <b class="text-emerald-700">tô xanh "Đang dùng"</b> là robot đang chạy bằng token của nó (gửi dữ liệu trong 2 phút gần nhất) — cảnh báo đang về bé ở cột "Bé dùng".
      </p>

      <form class="mt-4 flex flex-wrap gap-2" @submit.prevent="addDevice">
        <input v-model="deviceForm.name" placeholder="Tên robot (vd Robot bàn 1)" aria-label="Tên robot"
          class="w-full rounded-lg sm:w-auto sm:min-w-40 sm:flex-1 border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
        <input v-model="deviceForm.description" placeholder="Mô tả (không bắt buộc)" aria-label="Mô tả robot"
          class="w-full rounded-lg sm:w-auto sm:min-w-40 sm:flex-1 border border-slate-200 px-3 py-2 text-sm outline-none focus:border-brand-500" />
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

      <div class="mt-4 hidden overflow-x-auto sm:block">
        <table class="w-full text-sm">
          <thead class="text-left text-xs uppercase tracking-wide text-slate-500">
            <tr><th class="py-2 pr-3">Tên</th><th class="py-2 pr-3">Mô tả</th><th class="py-2 pr-3">Mã ghép</th><th class="py-2 pr-3">Bé dùng</th><th class="py-2 pr-3">Token</th><th class="py-2 pr-3">Trạng thái</th><th class="py-2 pr-3">Ngày tạo</th><th class="py-2 text-right">Thao tác</th></tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-for="d in devices" :key="d.id" :data-device="d.name" :data-live="isLive(d) || undefined"
              :class="isLive(d) ? 'bg-emerald-50' : ''">
              <td :class="isLive(d) ? 'border-l-4 border-emerald-500 font-semibold text-emerald-900' : 'border-l-4 border-transparent'" class="py-2.5 pl-2 pr-3 font-medium">{{ d.name }}
                <span v-if="d.self_registered" class="ml-1 rounded bg-brand-50 px-1.5 py-0.5 text-[11px] font-medium text-brand-700" data-part="self-registered">Tự đăng ký</span>
              </td>
              <td class="py-2.5 pr-3 text-slate-500">{{ d.description || '—' }}</td>
              <td class="py-2.5 pr-3 font-mono text-xs tracking-wider" data-pair-code>{{ d.pair_code || '—' }}</td>
              <td class="py-2.5 pr-3 text-slate-500">{{ d.student_nickname || 'Chưa ghép' }}</td>
              <td class="py-2.5 pr-3" data-part="token-state">
                <span v-if="isLive(d)" class="inline-flex items-center gap-1.5 rounded-full bg-emerald-600 px-2.5 py-0.5 text-xs font-semibold text-white">
                  <span class="relative flex size-2"><span class="absolute inline-flex size-full animate-ping rounded-full bg-white opacity-75" /><span class="relative inline-flex size-2 rounded-full bg-white" /></span>
                  Đang dùng
                </span>
                <span v-else class="text-xs text-slate-500">{{ seenText(d) }}</span>
              </td>
              <td class="py-2.5 pr-3">
                <button :disabled="deviceBusy" :aria-label="d.is_active ? 'Tắt robot' : 'Bật robot'" @click="toggleDevice(d)"
                  :class="d.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'"
                  class="rounded-full px-2.5 py-0.5 text-xs font-medium hover:opacity-80">{{ d.is_active ? 'Đang bật' : 'Đã tắt' }}</button>
              </td>
              <td class="py-2.5 pr-3 text-slate-500">{{ fmtDate(d.created_at) }}</td>
              <td class="py-2.5 text-right whitespace-nowrap">
                <button v-if="d.pair_code" class="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-brand-700 hover:bg-brand-50" @click="qrDevice = d"><QrCode class="size-3.5" /> Mã QR</button>
                <button :disabled="deviceBusy" class="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-medium text-brand-700 hover:bg-brand-50" @click="issueToken(d)"><KeyRound class="size-3.5" /> Cấp token</button>
                <button :disabled="deviceBusy" class="rounded-lg px-2 py-1 text-xs text-slate-600 hover:bg-slate-100" @click="revokeToken(d)">Thu hồi token</button>
                <button :disabled="deviceBusy" aria-label="Xóa robot" class="rounded-lg p-1 text-rose-600 hover:bg-rose-50" @click="removeDevice(d)"><Trash2 class="size-4" /></button>
              </td>
            </tr>
            <tr v-if="!devices.length"><td colspan="8" class="py-6 text-center text-slate-400">{{ loading ? 'Đang tải...' : 'Chưa có robot nào' }}</td></tr>
          </tbody>
        </table>
      </div>
      <!-- Điện thoại: mỗi robot một thẻ -->
      <ul class="mt-4 space-y-2 sm:hidden" data-mobile-list="devices">
        <li v-for="d in devices" :key="d.id" :data-device="d.name" :data-live="isLive(d) || undefined"
          :class="isLive(d) ? 'border-emerald-400 bg-emerald-50 ring-2 ring-emerald-200' : 'border-slate-200'" class="rounded-xl border p-3">
          <div class="flex items-center justify-between gap-2">
            <p class="min-w-0 truncate font-medium">{{ d.name }}
              <span v-if="d.self_registered" class="ml-1 rounded bg-brand-50 px-1.5 py-0.5 text-[11px] font-medium text-brand-700">Tự đăng ký</span>
            </p>
            <button :disabled="deviceBusy" :aria-label="d.is_active ? 'Tắt robot' : 'Bật robot'" @click="toggleDevice(d)"
              :class="d.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'"
              class="shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium">{{ d.is_active ? 'Đang bật' : 'Đã tắt' }}</button>
          </div>
          <p class="mt-0.5 text-xs text-slate-500">{{ d.description || 'Không có mô tả' }} · tạo {{ fmtDate(d.created_at) }}</p>
          <p class="mt-1 text-xs text-slate-600">Mã ghép <span class="font-mono tracking-wider">{{ d.pair_code || '—' }}</span> · {{ d.student_nickname ? 'bé ' + d.student_nickname : 'chưa ghép' }}</p>
          <p class="mt-1 text-xs" data-part="token-state">
            <span v-if="isLive(d)" class="inline-flex items-center gap-1.5 rounded-full bg-emerald-600 px-2.5 py-0.5 font-semibold text-white">
              <span class="size-2 animate-pulse rounded-full bg-white" /> Đang dùng
            </span>
            <span v-else class="text-slate-500">{{ seenText(d) }}</span>
          </p>
          <div class="mt-2 flex flex-wrap gap-2">
            <button v-if="d.pair_code" class="inline-flex items-center gap-1 rounded-lg border border-brand-200 px-3 py-1.5 text-sm font-medium text-brand-700" @click="qrDevice = d"><QrCode class="size-4" /> Mã QR</button>
            <button :disabled="deviceBusy" class="inline-flex items-center gap-1 rounded-lg border border-brand-200 px-3 py-1.5 text-sm font-medium text-brand-700" @click="issueToken(d)"><KeyRound class="size-4" /> Cấp token</button>
            <button :disabled="deviceBusy" class="rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-600" @click="revokeToken(d)">Thu hồi token</button>
            <button :disabled="deviceBusy" aria-label="Xóa robot" class="ml-auto rounded-lg border border-rose-200 p-1.5 text-rose-600" @click="removeDevice(d)"><Trash2 class="size-4" /></button>
          </div>
        </li>
        <li v-if="!devices.length" class="py-6 text-center text-sm text-slate-400">{{ loading ? 'Đang tải...' : 'Chưa có robot nào' }}</li>
      </ul>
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

      <div class="mt-4 hidden overflow-x-auto sm:block">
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
            <tr v-if="!providers.length"><td colspan="5" class="py-6 text-center text-slate-400">{{ loading ? 'Đang tải...' : 'Chưa có nhà cung cấp nào — robot đang dùng Gemini trong file .env' }}</td></tr>
          </tbody>
        </table>
      </div>
      <!-- Điện thoại: mỗi nhà cung cấp một thẻ -->
      <ul class="mt-4 space-y-2 sm:hidden" data-mobile-list="providers">
        <li v-for="p in providers" :key="p.id" class="rounded-xl border border-slate-200 p-3">
          <div class="flex items-center justify-between gap-2">
            <p class="min-w-0 truncate font-medium">{{ p.name }}</p>
            <span :class="p.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'" class="shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium">
              {{ p.is_active ? 'Đang dùng' : 'Không dùng' }}
            </span>
          </div>
          <p class="mt-0.5 truncate text-xs text-slate-500"><span class="font-mono">{{ p.model }}</span> · {{ p.base_url }}</p>
          <div class="mt-2 flex flex-wrap gap-2">
            <button :disabled="providerBusy" class="inline-flex items-center gap-1 rounded-lg border border-brand-200 px-3 py-1.5 text-sm font-medium text-brand-700" @click="checkProvider(p)"><Wifi class="size-4" /> Kiểm tra</button>
            <button :disabled="providerBusy" class="rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-600" @click="editProvider(p)">Sửa</button>
            <button :disabled="providerBusy" aria-label="Xóa nhà cung cấp" class="ml-auto rounded-lg border border-rose-200 p-1.5 text-rose-600" @click="removeProvider(p)"><Trash2 class="size-4" /></button>
          </div>
        </li>
        <li v-if="!providers.length" class="py-6 text-center text-sm text-slate-400">{{ loading ? 'Đang tải...' : 'Chưa có nhà cung cấp nào — robot đang dùng Gemini trong file .env' }}</li>
      </ul>
    </section>
    <RobotQrDialog v-if="qrDevice?.pair_code" :name="qrDevice.name" :pair-code="qrDevice.pair_code" @close="qrDevice = null" />
  </div>
</template>
