const msg = document.getElementById('msg');

window.vekto.getConfig().then((cfg) => {
  document.getElementById('provider').value = cfg.provider || 'gemini';
  document.getElementById('geminiModel').value = cfg.gemini_model || '';
  document.getElementById('nvidiaModel').value = cfg.nvidia_model || '';
  document.getElementById('wakeWord').value = cfg.wake_word || '';
  document.getElementById('whisperModel').value = cfg.whisper_model || 'base';
  document.getElementById('whisperLanguage').value = cfg.whisper_language || 'en';
  document.getElementById('alwaysListen').checked = Boolean(cfg.always_listen);
  document.getElementById('requireWakeWord').checked = cfg.require_wake_word !== false;
  document.getElementById('persistentBrowser').checked = Boolean(cfg.browser_persistent_context);
  document.getElementById('startUrl').value = cfg.browser_start_url || '';
  if (cfg.gemini_api_key_masked) document.getElementById('geminiKey').placeholder = cfg.gemini_api_key_masked;
  if (cfg.nvidia_api_key_masked) document.getElementById('nvidiaKey').placeholder = cfg.nvidia_api_key_masked;
}).catch(() => {
  msg.className = 'msg err';
  msg.textContent = 'Unable to load settings. Make sure the Core Hub is running.';
});

document.getElementById('save').addEventListener('click', async () => {
  try {
    await window.vekto.saveConfig({
      provider: document.getElementById('provider').value,
      gemini_api_key: document.getElementById('geminiKey').value.trim(),
      gemini_model: document.getElementById('geminiModel').value.trim(),
      nvidia_api_key: document.getElementById('nvidiaKey').value.trim(),
      nvidia_model: document.getElementById('nvidiaModel').value.trim(),
      wake_word: document.getElementById('wakeWord').value.trim(),
      whisper_model: document.getElementById('whisperModel').value.trim(),
      whisper_language: document.getElementById('whisperLanguage').value.trim(),
      always_listen: document.getElementById('alwaysListen').checked,
      require_wake_word: document.getElementById('requireWakeWord').checked,
      browser_persistent_context: document.getElementById('persistentBrowser').checked,
      browser_start_url: document.getElementById('startUrl').value.trim(),
    });
    msg.className = 'msg';
    msg.textContent = 'Saved! Settings apply dynamically.';
  } catch {
    msg.className = 'msg err';
    msg.textContent = 'Failed to save. Make sure the Vekto Core Hub is running.';
  }
});
