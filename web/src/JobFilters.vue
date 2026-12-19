<script setup lang="ts">
import { computed } from "vue";
import { Search, SlidersHorizontal } from "lucide-vue-next";
import { states, categories, type Status } from "./model";
import { defaults, topics, type Filters } from "./useJobRoute";
const props = defineProps<{
  view: number;
  status: Status;
  filters: Filters;
  expired: number;
}>();
const emit = defineEmits<{
  update: [Partial<Filters>];
  status: [Status];
  cleanup: [];
}>();
function field<K extends keyof Filters>(key: K) {
  return computed({
    get: () => props.filters[key],
    set: (value: Filters[K]) => emit("update", { [key]: value }),
  });
}
const q = field("q"),
  location = field("location"),
  tag = field("tag"),
  sort_by = field("sort_by"),
  include_expired = field("include_expired");
</script>
<template>
  <div class="filters">
    <div class="tabs" v-if="view === 3">
      <button
        v-for="s in ['saved', 'applied', 'ignored'] as const"
        :key="s"
        :class="{ active: status === s }"
        @click="emit('status', s)"
      >
        {{ states[s] }}
      </button>
    </div>
    <div class="tools">
      <label
        ><Search /><input
          type="search"
          v-model.trim="q"
          placeholder="搜索岗位、单位"
          maxlength="120"
      /></label>
      <input
        list="cities"
        maxlength="120"
        placeholder="工作地区"
        v-model.trim="location"
      /><datalist id="cities">
        <option v-for="c in ['河南', '陕西', '西安', '山东', '重庆']">
          {{ c }}
        </option>
      </datalist>
      <select v-model="tag" aria-label="专题">
        <option value="">全部专题</option>
        <option v-for="tag in topics" :key="tag">
          {{ tag }}
        </option>
      </select>
      <select v-if="view !== 2" v-model="sort_by" aria-label="排序">
        <option value="latest">最新收录</option>
        <option value="deadline">截止优先</option>
      </select>
    </div>
    <div class="tabs">
      <button
        v-for="c in ['', ...categories]"
        :class="{ active: filters.category === c }"
        @click="emit('update', { category: c })"
      >
        {{ c || "全部" }}</button><button @click="emit('update', defaults)">
        <SlidersHorizontal />重置
      </button>
      <label v-if="view === 1" class="exp-toggle">
        <input type="checkbox" v-model="include_expired" />
        <span>显示已截止/超期（{{ expired }}）</span>
      </label>
      <button
        v-if="view === 1 && expired > 0"
        type="button"
        class="hot"
        @click="emit('cleanup')"
      >
        一键清理过期
      </button>
    </div>
  </div>
</template>
