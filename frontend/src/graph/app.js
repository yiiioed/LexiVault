import './api.js';
import { startGraph } from './graph.js';

const api = window.GraphAPI;

(async () => {
  try {
    await api.refresh();
    startGraph();
  } catch (error) {
    console.error('主题图谱加载失败：', error);
  }
})();
