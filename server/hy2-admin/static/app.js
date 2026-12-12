import { setupNavigation } from './navigation.js';
import { setupForms } from './forms.js';
import { setupChart } from './chart.js';
import { setupPolling } from './polling.js';

const canvas = document.querySelector('#traffic-chart');
const chart = setupChart(canvas);
setupNavigation(chart.drawChart);
setupForms();
if (canvas) setupPolling(canvas, chart);
