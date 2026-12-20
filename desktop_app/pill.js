const pill = document.getElementById('pill');
const statusText = document.getElementById('status');
const subtitle = document.getElementById('subtitle');
let wakeLabel = 'Hey Vekto';
let alwaysListen = false;
let manualListening = false;
let currentState = 'idle';
let lastTranscriptAt = 0;
let lastActionAt = 0;
let stateUpdatedAt = 0;
let subtitleQueue = [];
let subtitleBusy = false;
let subtitleTimer;
let subtitleHideTimer;

function showStatus(state) {
  currentState = state;
  pill.classList.remove('listening', 'thinking', 'acting', 'offline', 'error');
  if (state === 'listening') {
    pill.classList.add('listening');
    statusText.textContent = 'Listening for ' + wakeLabel;
  } else if (state === 'thinking') {
    pill.classList.add('thinking');
    statusText.textContent = 'Thinking...';
  } else if (state === 'acting') {
    pill.classList.add('acting');
    statusText.textContent = 'Acting...';
  } else if (state === 'offline') {
    pill.classList.add('offline');
    statusText.textContent = alwaysListen ? 'Wake listener unavailable' : 'Start core hub';
  } else if (state === 'error') {
    pill.classList.add('error');
    statusText.textContent = 'Something went wrong';
  } else if (state === 'starting') {
    pill.classList.add('thinking');
    statusText.textContent = 'Starting wake listener...';
  } else {
    statusText.textContent = manualListening ? 'Listening...' : wakeLabel;
  }
}

function scheduleSubtitleHide() {
  clearTimeout(subtitleHideTimer);
  if (currentState !== 'idle' && currentState !== 'listening') return;
  subtitleHideTimer = setTimeout(() => {
    if (!subtitleBusy && subtitleQueue.length === 0) subtitle.hidden = true;
  }, 4000);
}

function showNextSubtitle() {
  if (subtitleQueue.length === 0) {
    subtitleBusy = false;
    scheduleSubtitleHide();
    return;
  }
  clearTimeout(subtitleHideTimer);
  subtitleBusy = true;
  subtitle.textContent = subtitleQueue.shift();
  subtitle.hidden = false;
  clearTimeout(subtitleTimer);
  subtitleTimer = setTimeout(showNextSubtitle, 950);
}

function queueSubtitle(text) {
  if (!text) return;
  subtitleQueue.push(text);
  if (!subtitleBusy) showNextSubtitle();
}

function stateSubtitle(state) {
  if (state === 'listening') return 'Listening for ' + wakeLabel;
  if (state === 'thinking') return 'Thinking...';
  if (state === 'acting') return 'Acting...';
  if (state === 'error') return 'Vekto encountered an error';
  if (state === 'idle') return 'Ready';
  return '';
}

function updateSubtitle(status) {
  const transcriptAt = Number(status.last_transcript_at) || 0;
  if (status.last_transcript && transcriptAt > lastTranscriptAt) {
    lastTranscriptAt = transcriptAt;
    queueSubtitle('Heard: ' + status.last_transcript);
  }

  const updatedAt = Number(status.state_updated_at) || 0;
  if (updatedAt > stateUpdatedAt) {
    stateUpdatedAt = updatedAt;
    queueSubtitle(stateSubtitle(status.state));
  }

  const actionAt = Number(status.last_action_at) || 0;
  if (status.last_action && actionAt > lastActionAt) {
    lastActionAt = actionAt;
    queueSubtitle(status.last_action);
  }
}

async function toggleManualListening() {
  if (alwaysListen) return;
  if (manualListening) {
    manualListening = false;
    showStatus('idle');
    window.vekto.stop().catch(() => {});
    return;
  }
  manualListening = true;
  showStatus('listening');
  try {
    await window.vekto.wake();
  } catch {
    showStatus('offline');
  } finally {
    manualListening = false;
    showStatus('idle');
  }
}

window.vekto.getConfig().then((cfg) => {
  if (cfg.wake_word) {
    wakeLabel = cfg.wake_word.replace(/\b\w/g, (character) => character.toUpperCase());
  }
  alwaysListen = Boolean(cfg.always_listen);
}).catch(() => {});

window.vekto.onAgentStatus((status) => {
  alwaysListen = Boolean(status.always_listen);
  const state = status.state || 'idle';
  updateSubtitle(status);
  if (alwaysListen && !status.wake_daemon_running && (state === 'idle' || state === 'listening')) {
    showStatus('starting');
  } else {
    showStatus(state);
  }
});

pill.addEventListener('click', (event) => {
  if (event.target.id !== 'gear') toggleManualListening();
});
document.getElementById('gear').addEventListener('click', () => window.vekto.openSettings());
window.vekto.onToggleListening(toggleManualListening);
