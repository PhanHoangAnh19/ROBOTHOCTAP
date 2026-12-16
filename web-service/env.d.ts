/// <reference types="vite/client" />
declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<object, object, unknown>
  export default component
}

interface ImportMetaEnv {
  /** Địa chỉ dashboard trong mạng Wi-Fi (vite.config.ts tính lúc chạy), dùng cho mã QR ghép robot */
  readonly VITE_LAN_URL: string
}
