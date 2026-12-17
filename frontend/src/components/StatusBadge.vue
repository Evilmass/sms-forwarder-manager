<template>
  <el-tag :type="display.type" effect="light" size="small" class="status-badge">{{
    display.label
  }}</el-tag>
</template>
<script setup>
import { computed } from 'vue'
import { statusPresentation } from '../utils/status.js'
const props = defineProps({ status: String })
const display = computed(() => statusPresentation(props.status))
</script>
