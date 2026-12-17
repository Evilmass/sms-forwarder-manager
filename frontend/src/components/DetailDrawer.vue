<template>
  <el-drawer
    :model-value="modelValue"
    :title="title"
    size="560px"
    class="detail-drawer"
    @update:model-value="$emit('update:modelValue', $event)"
    destroy-on-close
  >
    <slot />
  </el-drawer>
</template>
<script setup>
import { ElDrawer } from 'element-plus'
import 'element-plus/es/components/drawer/style/css'
defineProps({ modelValue: Boolean, title: String })
defineEmits(['update:modelValue'])
</script>
