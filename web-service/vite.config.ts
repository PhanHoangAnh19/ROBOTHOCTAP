import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'
import path from 'node:path'
import os from 'node:os'

// Backend FastAPI của nhóm BE (mặc định cổng 8000).
const API = process.env.VITE_API_URL || 'http://127.0.0.1:8000'
const PORT = 5173

/** Địa chỉ của máy này trong mạng Wi-Fi (vd http://192.168.1.10:5173), để mã QR trên robot trỏ tới được
 *  khi admin đang mở dashboard bằng localhost. Đặt PUBLIC_URL để dùng địa chỉ khác (vd tên miền thật). */
function lanUrl(): string {
  if (process.env.PUBLIC_URL) return process.env.PUBLIC_URL.replace(/\/$/, '')
  const ips = Object.values(os.networkInterfaces())
    .flat()
    .filter((a) => a && a.family === 'IPv4' && !a.internal)
    .map((a) => a!.address)
  // Ưu tiên dải Wi-Fi gia đình / trường học, bỏ qua card ảo (Docker, VirtualBox...)
  const ip = ips.find((a) => a.startsWith('192.168.')) ?? ips.find((a) => a.startsWith('10.')) ?? ips[0]
  return ip ? `http://${ip}:${PORT}` : ''
}

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  define: { 'import.meta.env.VITE_LAN_URL': JSON.stringify(lanUrl()) },
  resolve: { alias: { '@': path.resolve(__dirname, './src') } },
  server: {
    port: PORT,
    // Mở cho điện thoại cùng Wi-Fi truy cập (demo quét mã QR); máy tính vẫn dùng http://localhost:5173
    host: true,
    // Proxy để trình duyệt gọi cùng origin, không vướng CORS
    proxy: {
      '/events': API,
      '/sensor-event': API,
      '/ask-ai': API,
      '/llm-logs': API,
      '/api': API, // /api/v1/... (đăng nhập, /auth/me, API có phân quyền)
    },
  },
})
