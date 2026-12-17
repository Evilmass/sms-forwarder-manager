<template>
  <div class="list-pagination">
    <span class="muted text-small">共 {{ total }} 条记录</span>
    <el-pagination
      :current-page="page"
      :page-size="size"
      :page-sizes="[10, 20, 50, 100]"
      :total="total"
      layout="sizes, prev, pager, next"
      :pager-count="5"
      @update:current-page="$emit('update:page', $event)"
      @update:page-size="$emit('update:size', $event)"
      @current-change="$emit('page-change')"
      @size-change="$emit('size-change')"
    />
  </div>
</template>
<script setup>
import { ElPagination } from 'element-plus'
import 'element-plus/es/components/pagination/style/css'
defineProps({ page: Number, size: Number, total: Number })
defineEmits(['update:page', 'update:size', 'page-change', 'size-change'])
</script>
