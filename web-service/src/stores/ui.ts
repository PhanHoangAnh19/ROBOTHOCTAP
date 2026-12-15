// Trạng thái giao diện dùng chung: hộp thoại "Nạp bài học", menu điện thoại.
import { reactive } from 'vue'

export const ui = reactive({
  lessonDialogOpen: false,
  lessonAttachment: '' as string, // tên file kéo thả vào
  sidebarOpen: false, // menu trên điện thoại
})

export function openLessonDialog(attachment = '') {
  ui.lessonAttachment = attachment
  ui.lessonDialogOpen = true
}
