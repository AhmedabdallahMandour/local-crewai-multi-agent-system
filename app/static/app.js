const promptInput = document.querySelector('#prompt');
const runButton = document.querySelector('#runButton');
const charCount = document.querySelector('#charCount');
const runState = document.querySelector('#runState');
const activity = document.querySelector('#activity');
const resultSection = document.querySelector('#resultSection');
const resultElement = document.querySelector('#result');
let resultMarkdown = '';
let running = false;

const labels = {
  requirements: 'Requirements Analyst is defining actors, rules, and scope…',
  architecture: 'Software Architect is designing components and data flow…',
  database: 'Database Designer is modeling entities and constraints…',
  review: 'Technical Reviewer is checking risks and contradictions…',
  manager: 'Engineering Manager is synthesizing the final brief…'
};

function updateComposer() {
  const length = promptInput.value.length;
  charCount.textContent = `${length.toLocaleString()} / 10,000`;
  runButton.disabled = running || length < 10;
}

function resetPipeline() {
  document.querySelectorAll('.node').forEach(node => {
    node.classList.remove('running', 'completed', 'failed');
    node.querySelector('.node-status').textContent = 'Waiting';
  });
  resultSection.hidden = true;
  resultMarkdown = '';
}

function setActivity(message, state = '') {
  activity.className = `activity ${state}`;
  activity.lastElementChild.textContent = message;
}

function setNode(nodeName, status) {
  const node = document.querySelector(`[data-node="${nodeName}"]`);
  if (!node) return;
  node.classList.remove('running', 'completed', 'failed');
  node.classList.add(status);
  node.querySelector('.node-status').textContent = status === 'completed' ? 'Done' : status;
}

function renderMarkdown(source) {
  const escaped = source.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const lines = escaped.split('\n');
  let html = '', inList = false, inCode = false;
  for (let line of lines) {
    if (line.startsWith('```')) {
      if (inList) { html += '</ul>'; inList = false; }
      html += inCode ? '</code></pre>' : '<pre><code>';
      inCode = !inCode; continue;
    }
    if (inCode) { html += `${line}\n`; continue; }
    if (/^[-*] /.test(line)) {
      if (!inList) { html += '<ul>'; inList = true; }
      html += `<li>${inline(line.slice(2))}</li>`; continue;
    }
    if (inList) { html += '</ul>'; inList = false; }
    const heading = line.match(/^(#{1,3})\s+(.+)/);
    if (heading) html += `<h${heading[1].length}>${inline(heading[2])}</h${heading[1].length}>`;
    else if (line.trim()) html += `<p>${inline(line)}</p>`;
  }
  if (inList) html += '</ul>';
  if (inCode) html += '</code></pre>';
  return html;
}

function inline(text) {
  return text.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/`([^`]+)`/g, '<code>$1</code>');
}

async function runWorkflow() {
  if (running || promptInput.value.trim().length < 10) return;
  running = true; updateComposer(); resetPipeline();
  runState.textContent = 'Running'; runState.className = 'run-state running';
  setActivity('Preparing your agent workflow…', 'live');
  document.querySelector('#workspace').scrollIntoView({ behavior: 'smooth', block: 'center' });
  try {
    const response = await fetch('/api/runs', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ feature_request: promptInput.value.trim() })
    });
    if (!response.ok) throw new Error((await response.json()).detail || 'Could not start workflow');
    const { run_id } = await response.json();
    const stream = new EventSource(`/api/runs/${run_id}/events`);
    stream.onmessage = ({ data }) => {
      const event = JSON.parse(data);
      if (event.type === 'status') {
        setNode(event.node, event.status);
        if (event.status === 'running') setActivity(labels[event.node], 'live');
      } else if (event.type === 'result') {
        resultMarkdown = event.result;
        resultElement.innerHTML = renderMarkdown(resultMarkdown);
        resultSection.hidden = false;
      } else if (event.type === 'error') {
        document.querySelector('.node.running')?.classList.add('failed');
        runState.textContent = 'Failed'; runState.className = 'run-state error';
        setActivity(`Workflow failed: ${event.message}`, 'error');
      } else if (event.type === 'done') {
        stream.close(); running = false; updateComposer();
        if (!document.querySelector('.node.failed')) {
          runState.textContent = 'Complete'; runState.className = 'run-state complete';
          setActivity('Your technical brief is ready.');
          resultSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }
    };
    stream.onerror = () => {
      stream.close(); running = false; updateComposer();
      if (runState.textContent === 'Running') {
        runState.textContent = 'Disconnected'; runState.className = 'run-state error';
        setActivity('The live connection was interrupted.', 'error');
      }
    };
  } catch (error) {
    running = false; updateComposer();
    runState.textContent = 'Failed'; runState.className = 'run-state error';
    setActivity(error.message, 'error');
  }
}

promptInput.addEventListener('input', updateComposer);
promptInput.addEventListener('keydown', event => {
  if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') runWorkflow();
});
runButton.addEventListener('click', runWorkflow);
document.querySelector('#copyButton').addEventListener('click', async event => {
  await navigator.clipboard.writeText(resultMarkdown);
  event.currentTarget.textContent = 'Copied!';
  setTimeout(() => event.currentTarget.textContent = 'Copy', 1500);
});
document.querySelector('#downloadButton').addEventListener('click', () => {
  const url = URL.createObjectURL(new Blob([resultMarkdown], { type: 'text/markdown' }));
  const link = Object.assign(document.createElement('a'), { href: url, download: 'technical-brief.md' });
  link.click(); URL.revokeObjectURL(url);
});

fetch('/health').then(response => response.json()).then(data => {
  const health = document.querySelector('.health'); health.classList.add('ok');
  document.querySelector('#healthText').textContent = `${data.model} · Online`;
}).catch(() => {
  document.querySelector('.health').classList.add('error');
  document.querySelector('#healthText').textContent = 'Service unavailable';
});
