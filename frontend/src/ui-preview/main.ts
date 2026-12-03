import { createApp } from 'vue'
import App from '../App.vue'
import { installPreviewApi } from './mockApi'
import '../style.css'
import '../styles/document-preview.css'
import '../styles/sidebar.css'
import '../styles/context-usage.css'
import '../styles/tokens.css'
import '../styles/motion.css'

installPreviewApi()
createApp(App).mount('#app')
