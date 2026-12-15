<script setup lang="ts">
import { useRoute } from 'vue-router'
import AppLayout from '@/layouts/AppLayout.vue'

const route = useRoute()
</script>

<template>
  <!-- Trang đăng nhập không có menu bên trái và không tải dữ liệu dashboard -->
  <RouterView v-if="route.meta.public" />
  <AppLayout v-else-if="route.matched.length">
    <RouterView />
  </AppLayout>
</template>
