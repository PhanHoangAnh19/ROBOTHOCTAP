import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './style.css'

// Chart.js không nạp ở đây: mỗi biểu đồ tự import './components/charts/setup', nên thư viện chỉ tải
// khi mở trang có biểu đồ (trang đăng nhập, trang quản trị không phải tải Chart.js).
createApp(App).use(router).mount('#app')
