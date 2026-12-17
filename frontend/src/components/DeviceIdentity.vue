<template>
  <div class="device-identity">
    <span class="device-name">{{
      alias || device?.alias || device?.device_id || deviceId || '—'
    }}</span>
    <code v-if="alias || device?.alias">{{ device?.device_id || deviceId }}</code>
    <span v-if="model" class="muted text-small">{{ model }}</span>
  </div>
</template>
<script setup>
defineProps({ device: Object, deviceId: String, alias: String, model: String })
</script>
