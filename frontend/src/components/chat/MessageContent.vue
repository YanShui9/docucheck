<script setup lang="ts">
import { computed } from 'vue'
import MarkdownIt from 'markdown-it'

const props = defineProps<{ text: string }>()
const markdown = new MarkdownIt({ html: false, breaks: true, linkify: false }).disable('image')
markdown.validateLink = url => /^https?:\/\//i.test(url)
markdown.renderer.rules.table_open = () => '<div class="message-table-scroll"><table>\n'
markdown.renderer.rules.table_close = () => '</table></div>\n'
const html = computed(() => markdown.render(props.text))
</script>

<template>
  <div class="message-content" v-html="html" />
</template>
