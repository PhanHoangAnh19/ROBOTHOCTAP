<script setup lang="ts">
// Mã QR ghép robot: phụ huynh quét bằng điện thoại -> mở /ghep-robot?ma=<mã ghép> trên dashboard.
// Dùng để in tem dán lên robot, hoặc cho robot (Raspberry Pi) hiện cùng đường link này trên màn hình.
import { computed, onMounted, ref } from 'vue'
import QRCode from 'qrcode'
import { Download, QrCode, X } from 'lucide-vue-next'

const props = defineProps<{ name: string; pairCode: string }>()
const emit = defineEmits<{ close: [] }>()

const LOCAL = ['localhost', '127.0.0.1', '[::1]']
/** Đang mở bằng localhost thì điện thoại không vào được: dùng địa chỉ Wi-Fi của máy (vite.config.ts) */
const base = computed(() =>
  LOCAL.includes(location.hostname) ? import.meta.env.VITE_LAN_URL || location.origin : location.origin,
)
const link = computed(() => `${base.value}/ghep-robot?ma=${props.pairCode}`)
const unreachable = computed(() => LOCAL.includes(new URL(base.value).hostname))
const image = ref('')

onMounted(async () => {
  image.value = await QRCode.toDataURL(link.value, { width: 480, margin: 2, errorCorrectionLevel: 'M' })
})
</script>

<template>
  <div class="fixed inset-0 z-[60] grid place-items-center bg-black/40 p-4" role="dialog" aria-modal="true" :aria-label="`Mã QR của ${name}`" @click.self="emit('close')">
    <div class="w-full max-w-sm rounded-2xl bg-white p-5 shadow-xl" data-dialog="robot-qr">
      <div class="flex items-start justify-between gap-3">
        <div>
          <h2 class="flex items-center gap-2 font-semibold"><QrCode class="size-5 text-brand-600" />Mã QR ghép robot</h2>
          <p class="mt-0.5 text-sm text-slate-500">{{ name }}</p>
        </div>
        <button class="rounded-lg p-1 text-slate-400 hover:bg-slate-100" aria-label="Đóng" @click="emit('close')"><X class="size-5" /></button>
      </div>

      <img v-if="image" :src="image" :alt="`Mã QR mở ${link}`" class="mx-auto mt-4 size-60 rounded-lg border border-slate-100" data-part="qr" />
      <p class="mt-2 text-center font-mono text-lg tracking-[0.3em]">{{ pairCode }}</p>
      <p class="mt-2 break-all rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600" data-part="link">{{ link }}</p>
      <p v-if="unreachable" class="mt-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
        Không tìm thấy địa chỉ Wi-Fi của máy này nên điện thoại sẽ không mở được link. Kiểm tra máy đã nối Wi-Fi chưa.
      </p>
      <p v-else class="mt-2 text-xs text-slate-500">
        Phụ huynh quét bằng camera điện thoại (cùng Wi-Fi với máy chạy dashboard), đăng ký / đăng nhập rồi chọn con. Robot tự kết nối sau khi ghép.
      </p>

      <a v-if="image" :href="image" :download="`ma-qr-${pairCode}.png`"
        class="mt-4 flex items-center justify-center gap-2 rounded-lg border border-brand-200 px-3 py-2 text-sm font-medium text-brand-700 hover:bg-brand-50">
        <Download class="size-4" />Tải ảnh QR để in tem
      </a>
    </div>
  </div>
</template>
