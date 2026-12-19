<script setup lang="ts">
import { Inbox, RefreshCw, CircleAlert } from "lucide-vue-next";
defineProps<{
  error?: string;
  loading?: boolean;
  loadingText?: string;
  emptyText: string;
}>();
defineEmits<{ retry: [] }>();
</script>
<template>
  <div
    class="empty request-state"
    :role="error ? 'alert' : 'status'"
    :aria-busy="!error && loading"
  >
    <template v-if="error">
      <CircleAlert aria-hidden="true" /><span>{{ error }}</span>
      <button type="button" @click="$emit('retry')">重试</button>
    </template>
    <template v-else-if="loading"
      ><RefreshCw class="spin" aria-hidden="true" />{{
        loadingText || "加载中…"
      }}</template
    >
    <template v-else><Inbox aria-hidden="true" />{{ emptyText }}</template>
  </div>
</template>
<style scoped>
.request-state {
  grid-template-columns: minmax(0, 1fr);
  gap: 10px;
  overflow-wrap: anywhere;
}
.request-state[role="alert"] svg {
  color: var(--crimson);
}
</style>
